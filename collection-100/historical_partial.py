"""Collect developer-authored intermediate commits where only a subset of original workflow files passed."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import re
import subprocess
from collect import ROOT,api,load,save,fetch

def archive(a):
    name=a['id'];taskdir=ROOT/'tasks'/name;t=load(taskdir/'task.json');repo=t['repository']['repo'];number=int(t['repository']['pr'].rsplit('/',1)[1])
    initial={r['workflow']:r['conclusion'] for r in t['workflow_runs'] if r['phase']=='fault'}
    eligible=[]
    for c in a['examined']:
        states={p:r['conclusion'] for p,r in c['workflows'].items()}
        if set(states)==set(initial) and {'success','failure'}<=set(states.values()) and any(v=='success' and initial[p]=='failure' for p,v in states.items()):eligible.append(c)
    if not eligible:return None
    c=eligible[-1];head=c['commit'];source=t['commits']['fault'];base='repos/'+repo
    folder=taskdir/'intermediate'/head;folder.mkdir(exist_ok=True,parents=True)
    diff=api(base+'/compare/'+source+'...'+head)
    if diff.get('status')!='ahead' or diff['merge_base_commit']['sha']!=source:return None
    ok,_=fetch(['gh','api','-H','Accept: application/vnd.github.diff',base+'/compare/'+source+'...'+head],folder/'developer-changes.patch')
    if not ok:return None
    results={}
    for path,v in c['workflows'].items():
        rid=int(v['url'].split('/')[-1]);run=api(base+f'/actions/runs/{rid}')
        assert run['head_sha']==head and run['path']==path and run['event']=='pull_request' and run['conclusion']==v['conclusion']
        assert [run['head_repository']['full_name'],run['head_branch']]==a['branches'][0] and (not run['pull_requests'] or any(p['number']==number for p in run['pull_requests']))
        jobs=[];page=1
        while True:
            b=api(base+f'/actions/runs/{rid}/jobs?per_page=100&page={page}')
            if 'jobs' not in b:raise ValueError((name,rid,'missing jobs'))
            jobs+=b['jobs']
            if len(b['jobs'])<100:break
            page+=1
        passed=[j for j in jobs if j['conclusion']=='success' and any(s['conclusion']=='success' for s in j['steps'])]
        failed=[j for j in jobs if j['conclusion']=='failure' and any(s['conclusion']=='failure' for s in j['steps'])]
        if v['conclusion']=='success' and not passed or v['conclusion']=='failure' and not failed:return None
        row=dict(id=rid,url=v['url'],fault=initial[path],intermediate=v['conclusion'],jobs=[dict(id=j['id'],name=j['name'],conclusion=j['conclusion'],failed_steps=[s['name'] for s in j['steps'] if s['conclusion']=='failure']) for j in jobs],failed_job_logs=[])
        for j in failed[:2]:
            raw=folder/f"job-{j['id']}.txt";gz=raw.with_suffix('.txt.gz')
            if not gz.is_file():
                ok,_=fetch(['gh','api','--allow-escape-sequences',base+f"/actions/jobs/{j['id']}/logs"],raw)
                if not ok:continue
                blob=raw.read_bytes()
                if not re.search(rb'\d{4}-\d\d-\d\dT\d\d:\d\d:',blob[:65536]):continue
                gz.write_bytes(gzip.compress(blob,mtime=0));raw.unlink()
            row['failed_job_logs'].append(dict(job=j['id'],file=gz.name,sha256=hashlib.sha256(gz.read_bytes()).hexdigest()))
        results[path]=row
    new_red=[p for p,r in results.items() if r['fault']=='success' and r['intermediate']=='failure']
    obs=dict(id=name,fault=source,partial=head,joint_green=a.get('nearest_sha'),states=results,newly_red=new_red,developer_delta='developer-changes.patch',local_causality='unverified')
    save(folder/'observation.json',obs)
    return dict(id=name,pr=t['repository']['pr'],partial=head,newly_red=new_red,failed_runs_with_logs=all(r['failed_job_logs'] for r in results.values() if r['intermediate']=='failure'),file=str((folder/'observation.json').relative_to(ROOT)))
def main():
    out=ROOT/'recent-90d';data=load(out/'nearest-joint-green.json')
    with ThreadPoolExecutor(5) as pool:found=[r for r in pool.map(archive,data) if r]
    save(out/'historical-partial-fixes.json',found);print(len(found),'complete mixed-state pairs;',sum(r['failed_runs_with_logs'] for r in found),'with intermediate logs;',sum(bool(r['newly_red']) for r in found),'observed green to red')
if __name__=='__main__':main()
