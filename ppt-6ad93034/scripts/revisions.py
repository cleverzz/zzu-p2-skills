import argparse
import json
import shutil
import zipfile
from pathlib import Path
from deck_integrity import sha


def capture(folder, path, expected, role):
    target = Path(folder)/'versions'
    target.mkdir(exist_ok=True)
    digest = sha(path)
    if digest != expected or not zipfile.is_zipfile(path):
        raise ValueError('Revision does not match the declared deck')
    snapshot = target/(digest+'.pptx')
    if not snapshot.exists():
        shutil.copyfile(path,snapshot)
    if sha(snapshot) != digest:
        raise ValueError('Corrupt snapshot: '+snapshot.name)
    return {'role':role, 'file':'versions/'+snapshot.name, 'sha256':digest}


def main():
    ap=argparse.ArgumentParser(description='Restore an archived source or result into a new file')
    ap.add_argument('folder',type=Path)
    ap.add_argument('--version',required=True,type=int)
    ap.add_argument('--role',choices=('source','result'),default='result')
    ap.add_argument('--out',required=True,type=Path)
    args=ap.parse_args()
    history=json.loads((args.folder/'version_history.json').read_text('utf8'))
    matches=[s for v in history if v.get('version')==args.version for s in v.get('snapshots',[]) if s['role']==args.role]
    if len(matches)!=1:
        raise ValueError('Select one archived version and role')
    record=matches[0]
    source=args.folder/'versions'/Path(record['file']).name
    if sha(source)!=record['sha256'] or not zipfile.is_zipfile(source):
        raise ValueError('Snapshot checksum mismatch')
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with source.open('rb') as f, args.out.open('xb') as dest:
        shutil.copyfileobj(f,dest)
    print(json.dumps({'restored':record,'version':args.version,'output':str(args.out)}))


if __name__=='__main__':
    main()
