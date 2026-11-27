"""Archive original CI artifacts and verify their association with the exact recorded run and commit."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from zipfile import ZipFile
from collect import ROOT,load,save

def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as stream:
        for block in iter(lambda:stream.read(2**20),b''):h.update(block)
    return h.hexdigest()
def stage(name):
    folder=ROOT/'tasks'/name;t=load(folder/'task.json');slug=t['repository']['repo']
    ep=ROOT.parent/'harder-prs/pending-episodes'/name
    original=load(ep/'episode.json')
    root=folder/'upstream-artifacts';root.mkdir(exist_ok=True)
    def fetch(pair):
        phase,run=pair
        rid=run['run_id'];rev=t['commits'][phase]
        stem=f'repos/{slug}/actions'
        page=json.loads(subprocess.check_output(['gh','api',f'{stem}/runs/{rid}/artifacts?per_page=100']))
        assert len(page['artifacts'])==page['total_count']
        items=[]
        for a in page['artifacts']:
            wf=a['workflow_run']
            assert wf['id']==rid and wf['head_sha']==rev
            rec={k:a[k] for k in ('id','name','size_in_bytes','digest','expired','created_at','expires_at')}
            if a['expired']:
                items.append(rec);continue
            dest=root/f"{rid}-{a['id']}.zip"
            if not dest.exists() or 'sha256:'+digest(dest)!=a['digest']:
                with tempfile.NamedTemporaryFile(dir=root,suffix='.partial') as tmp:
                    with open(tmp.name,'wb') as out:subprocess.run(['gh','api',f"{stem}/artifacts/{a['id']}/zip"],stdout=out,check=True)
                    temp=Path(tmp.name)
                    assert temp.stat().st_size==a['size_in_bytes'] and 'sha256:'+digest(temp)==a['digest']
                    import os
                    if not dest.exists():os.link(temp,dest)
                    else:
                        import shutil
                        shutil.copyfile(temp,dest)
            assert dest.stat().st_size==a['size_in_bytes'] and 'sha256:'+digest(dest)==a['digest']
            with ZipFile(dest) as z:
                members=[i for i in z.infolist() if not i.is_dir()]
                rec.update(archive=dest.name,members=len(members),extensions=Counter(Path(i.filename).suffix.lower() for i in members))
            items.append(rec)
        return dict(phase=phase,workflow=run['workflow'],run=rid,commit=rev,artifacts=items)
    pairs=[(s,r) for s in ('fault','repair') for r in original['workflow_runs'][s]]
    with ThreadPoolExecutor(3) as pool:rows=list(pool.map(fetch,pairs))
    save(root/'manifest.json',dict(id=name,pr=t['repository']['pr'],runs=rows))
    print(name,sum(len(a['artifacts']) for a in rows),'upstream artifacts',flush=True)
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('names',nargs='+')
    for name in parser.parse_args().names:stage(name)
