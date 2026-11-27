"""Find the first later jointly passing PR head for the target workflow files (CI-Repair-Bench §3.2)."""
from concurrent.futures import ThreadPoolExecutor
import csv
from collect import ROOT,load,save,api

from pr_identity import binding,confirmed

def examine(row):
    path=ROOT/'tasks'/row['id'];t=load(path/'task.json');proof=load(path/'ground-truth.json')
    slug=row['repo'];base='repos/'+slug
    targets=set(proof['states']['repair']);branches=set()
    pr=api(base+'/pulls/'+row['pr'].rsplit('/',1)[1]);unbound=[]
    for state in ['fault','repair']:
        for wf,r in proof['states'][state].items():
            data=api(base+'/actions/runs/'+str(r['id']))
            if binding(data,pr) not in confirmed:unbound.append(r['id'])
            branches.add(((data.get('head_repository') or {}).get('full_name'),data.get('head_branch')))
    out=dict(id=row['id'],observed_repair=t['commits']['repair'],workflow_files=sorted(targets),branches=[list(k) for k in sorted(branches,key=str)],examined=[])
    if unbound:return dict(out,status='branch_not_verified',unbound_runs=unbound)
    if len(branches)!=1 or not all(next(iter(branches))):
        return dict(out,status='branch_not_verified')
    branch=branches.pop();n=row['pr'].rsplit('/',1)[1];head=t['commits']['fault'];repair=t['commits']['repair']
    cs=[];page=1
    while True:
        batch=api(base+'/pulls/'+n+'/commits?per_page=100'+('' if page==1 else f'&page={page}'))
        if not isinstance(batch,list):return dict(out,status='commit_history_unavailable')
        cs.extend([x['sha'] for x in batch])
        if len(batch)<100:break
        page+=1
    if head not in cs or repair not in cs or cs.index(head)>=cs.index(repair):return dict(out,status='history_requires_manual_check')
    for sha in cs[cs.index(head)+1:cs.index(repair)]:
        runs=[];page=1
        while True:
            d=api(base+f'/actions/runs?head_sha={sha}&event=pull_request&per_page=100&page={page}')
            if not isinstance(d,dict) or 'workflow_runs' not in d:return dict(out,status='intermediate_runs_unavailable')
            runs.extend(d['workflow_runs'])
            if len(d['workflow_runs'])<100:break
            page+=1
        statuses={}
        for r in sorted(runs,key=lambda v:v['id']):
            if (r['head_sha']==sha and r['path'] in targets and ((r['head_repository'] or {}).get('full_name'),r['head_branch'])==branch and (not r['pull_requests'] or any(str(p['number'])==n for p in r['pull_requests']))):
                statuses[r['path']]=dict(conclusion=r['conclusion'],url=r['html_url'])
        out['examined'].append(dict(commit=sha,workflows=statuses))
        if set(statuses)==targets and all(v['conclusion']=='success' for v in statuses.values()):
            return dict(out,status='earlier_joint_green_found',nearest_sha=sha)
    return dict(out,status='verified_nearest_observed_joint_green',nearest_sha=repair)
if __name__=='__main__':
    folder=ROOT/'recent-90d';rows=list(csv.DictReader((folder/'catalog.csv').open()))
    with ThreadPoolExecutor(8) as pool:results=list(pool.map(examine,rows))
    save(folder/'nearest-joint-green.json',results)
    from collections import Counter
    print(Counter(r['status'] for r in results))
