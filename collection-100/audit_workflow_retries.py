"""Identify same-head retries and bind each observed job to its actual workflow run attempt."""
import csv
from collections import Counter,defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from collect import ROOT,api,load,save
from recover_exercised_reference import pages

out=ROOT/'recent-90d'
def inputs():
    chosen=defaultdict(dict)
    for row in csv.DictReader((out/'catalog.csv').open()):
        folder=ROOT/'tasks'/row['id']
        for r in load(folder/'task.json')['workflow_runs']:
            chosen[row['id']][r['id']]=(row['repo'],r['head_sha'],r['workflow'],r['phase'])
        for truth in [folder/'nearest-reference/ground-truth.json',*folder.glob('exercised-reference/*/ground-truth.json')]:
            if not truth.exists():continue
            t=load(truth)
            for wf,r in t['runs'].items():chosen[row['id']].setdefault(r['id'],(row['repo'],t['repair'],wf,'alternate_reference'))
    for extra in load(out/'combined-manifest.json')['supplemental_candidates']:
        ep=load((ROOT/extra['materials']).parent/'episode.json')
        for i,point in enumerate(ep['history']):
            for wf,r in point['workflows'].items():
                chosen[extra['id']][r['run_id']]=(extra['repository'],point['commit'],wf,'repair' if i==len(ep['history'])-1 else 'fault' if i==0 else 'partial')
    return chosen

def survey(row):
    name,run_id,info=row
    repo,head,wf,phase=info
    route=f'repos/{repo}/actions/runs/{run_id}'
    data=dict(id=name,run_id=run_id,head_sha=head,workflow=wf,phase=phase)
    try:
        latest=api(route)
        assert latest.get('head_sha')==head and latest['path']==wf and latest['event']=='pull_request',route
        total=latest['run_attempt']
        data.update(attempt_count=total)
        if total==1:
            data['status']='one_attempt'
            return data
        dest=ROOT/'tasks'/name/'retry-history'
        dest.mkdir(exist_ok=True)
        states=[];by_name=defaultdict(list)
        for attempt in range(1,total+1):
            path=route+f'/attempts/{attempt}'
            run=api(path)
            assert run['id']==run_id and run['run_attempt']==attempt and run['head_sha']==head and run['path']==wf
            jobs=pages(path+'/jobs?per_page=100','jobs')
            seen=set()
            entries=[]
            for job in jobs:
                assert job['run_id']==run_id and job['run_attempt']==attempt and job['head_sha']==head
                j=dict(id=job['id'],name=job['name'],conclusion=job['conclusion'],url=job['html_url'],steps=[dict(name=s['name'],conclusion=s['conclusion'],number=s['number']) for s in job.get('steps') or []])
                seen.add(j['id']);entries.append(j)
                by_name[j['name']].append((attempt,j['id'],j['conclusion']))
            assert len(seen)==len(jobs)
            states.append(dict(attempt=attempt,conclusion=run['conclusion'],logs_url=run['logs_url'],jobs=entries))
        changed=[]
        for job,obs in by_name.items():
            if len({o[0] for o in obs})!=len(obs):continue
            for before,after in zip(obs,obs[1:]):
                if {before[2],after[2]}=={'success','failure'}:
                    changed.append(dict(job=job,from_attempt=before[0],from_job=before[1],from_conclusion=before[2],to_attempt=after[0],to_job=after[1],to_conclusion=after[2]))
        save(dest/f'{run_id}.json',dict(run=data.copy(),attempts=states,observed_changes=changed))
        data.update(status='attempt_history_verified',attempt_states=[r['conclusion'] for r in states],named_job_changes=len(changed),
                    same_head_failure_then_success=any(c['from_conclusion']=='failure' for c in changed),
                    proof=str((dest/f'{run_id}.json').relative_to(ROOT)))
    except Exception as exc:
        data.update(status='needs_review',reason=str(exc)[:240])
    return data

if __name__=='__main__':
    selected=inputs()
    rows=[(name,rid,info) for name,runs in selected.items() for rid,info in runs.items()]
    with ThreadPoolExecutor(6) as pool:result=list(pool.map(survey,rows))
    save(out/'workflow-retry-audit.json',result)
    changed={r['id'] for r in result if r.get('same_head_failure_then_success') and r['phase'] in ('repair','alternate_reference')}
    summary=dict(prs=len(selected),runs=len(result),statuses=Counter(r['status'] for r in result),
                 prs_with_retries=len({r['id'] for r in result if r.get('attempt_count',0)>1}),
                 prs_with_failure_then_success_on_same_reference_head=sorted(changed),
                 scope='A same-head retry can change external inputs or runner state. A change in job status requires causal review before it can support a stable task.')
    save(out/'workflow-retry-summary.json',summary)
    print(summary['statuses'],'reference heads with retry changes',len(changed),flush=True)
