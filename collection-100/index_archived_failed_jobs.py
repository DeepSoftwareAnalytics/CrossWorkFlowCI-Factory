"""Bind failed-job transcripts from staged run archives to the selected task."""
import argparse
import gzip
import hashlib
import re
from zipfile import ZipFile
from collect import ROOT,H,load,save

def index(name):
    folder=ROOT/'tasks'/name
    ep=H/'pending-episodes'/name
    dataset=load(folder/'task.json')
    history=load(ep/'episode.json')
    runs={r['id']:r for r in dataset['workflow_runs'] if r['conclusion']=='failure'}
    indexed={l['job_id']:l for l in dataset['execution_logs'] if l['source']=='github_failed_job'}
    rows=[]
    for side,observations in history['workflow_runs'].items():
        for obs in observations:
            rid=obs['run_id']
            if rid not in runs:continue
            run=runs[rid]
            assert run['phase']==side and run['workflow']==obs['workflow']
            meta=obs['logs'];archive=ep/meta['file']
            assert meta['status']=='archived' and hashlib.sha256(archive.read_bytes()).hexdigest()==meta['sha256']
            with ZipFile(archive) as z:
                for job in run['jobs']:
                    if job['conclusion']!='failure':continue
                    matches=[m for m in z.namelist() if '/' not in m and re.sub(r'^\d+_', '', m)==job['name']+'.txt']
                    if len(matches)!=1:continue
                    member=matches[0];raw=z.read(member)
                    steps=[s for s in job['steps'] if s['conclusion']=='failure' and s['started_at'] and s['completed_at']]
                    times=[line[:19] for line in raw.decode(errors='replace').splitlines() if re.match(r'^\d{4}-\d{2}-\d{2}T',line)]
                    if not any(any(s['started_at'][:19]<=stamp<=s['completed_at'][:19] for stamp in times) for s in steps):continue
                    jid=job['id'];target=folder/'logs/github'/f'job-{jid}.txt.gz'
                    if jid not in indexed:
                        target.parent.mkdir(exist_ok=True,parents=True)
                        if not target.exists():target.write_bytes(gzip.compress(raw,mtime=0))
                        assert gzip.decompress(target.read_bytes())==raw
                        rec=dict(source='github_failed_job',phase=side,run_id=rid,job_id=jid,file=str(target.relative_to(folder)))
                        dataset['execution_logs'].append(rec)
                        indexed[jid]=rec
                    rows.append(dict(run=rid,attempt=meta['attempt'],job=jid,job_name=job['name'],member=member,
                        archive=str(archive.relative_to(ROOT.parent)),archive_sha256=meta['sha256'],
                        member_sha256=hashlib.sha256(raw).hexdigest(),catalog_log=indexed[jid]['file']))
    save(folder/'archived-failed-jobs.json',rows)
    save(folder/'task.json',dataset)
    print(name,len(rows),'failed job transcripts indexed',flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('ids',nargs='+')
    for name in p.parse_args().ids:index(name)
