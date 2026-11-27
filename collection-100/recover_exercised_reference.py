"""Locate a later observed PR commit that exercised all previously failing workflow jobs and steps."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
from archive_nearest import archive
from collect import ROOT, api, load, save
from verify_job_execution import required, evaluate

out=ROOT/'recent-90d'
def pages(route,key=None):
    for size in (100, 30, 10):
        query_route=route.replace('per_page=100',f'per_page={size}')
        all_rows=[]
        for page in range(1,1001):
            query=query_route+('' if page==1 and key is None else '&page='+str(page))
            data=api(query)
            rows=data.get(key) if key and isinstance(data,dict) else data if not key else None
            if not isinstance(rows,list):
                break
            all_rows.extend(rows)
            if len(rows)<size:
                if key and len(all_rows)!=data['total_count']:
                    break
                ids=[row.get('id',row.get('sha')) for row in all_rows]
                if len(ids)!=len(set(ids)):
                    break
                return all_rows
    raise ValueError('incomplete pagination '+route)

def run_jobs(base,run):
    rows=pages(base+'/actions/runs/'+str(run['id'])+'/jobs?per_page=100','jobs')
    return dict(id=run['id'],workflow=run['path'],url=run['html_url'],conclusion=run['conclusion'],
                jobs=[dict(id=j['id'],name=j['name'],url=j['html_url'],conclusion=j['conclusion'],steps=j['steps']) for j in rows])

def check(pair):
    audit,old=pair
    name=audit['id'];folder=ROOT/'tasks'/name
    task=load(folder/'task.json')
    base='repos/'+task['repository']['repo'];number=audit['pr'].split('/')[-1]
    fault=audit['fault']
    result=dict(id=name,fault=fault,previous_reference=audit['reference'],observations=[])
    dest=folder/'exercised-reference'
    try:
        if len(old['branches'])!=1:raise ValueError('multiple possible branches')
        branch=tuple(old['branches'][0])
        pr=api(base+'/pulls/'+number)
        seq=[v['sha'] for v in pages(base+'/pulls/'+number+'/commits?per_page=100')]
        assert fault in seq and pr['merged_at'] and len(set(seq))==len(seq)
        failures=[]
        needed=set(old['workflow_files'])
        for sha in seq[seq.index(fault):]:
            states={}
            rr=pages(base+'/actions/runs?head_sha='+sha+'&event=pull_request&per_page=100','workflow_runs')
            for r in sorted(rr,key=lambda r:r['id']):
                if not (r['event']=='pull_request' and r['head_sha']==sha and
                        ((r['head_repository'] or {}).get('full_name'),r['head_branch'])==branch and
                        pr['created_at'] <= r['created_at'] <= pr['merged_at'] and
                        (not r['pull_requests'] or any(str(p['number'])==number for p in r['pull_requests']))):
                    continue
                states[r['path']]=r
            red=[r for r in states.values() if r['conclusion']=='failure']
            for r in red:
                full=run_jobs(base,r)
                if not any(j['conclusion']=='failure' for j in full['jobs']):
                    raise ValueError('failed job inventory missing for '+r['html_url'])
                failures.append(dict(full,commit=sha))
                needed.add(r['path'])
            checks=required(failures)
            pending=sorted(p for p in needed if states.get(p,{}).get('conclusion')!='success')
            obs=dict(commit=sha,observed_workflows=len(states),failed=sorted(r['path'] for r in red),missing_or_non_green=pending)
            result['observations'].append(obs)
            if pending or sha==fault or len(checks)<2:continue
            if not all(re.fullmatch(r'\.github/workflows/[\w.-]+\.ya?ml',p) for p in needed):
                raise ValueError('workflow identity needs manual review')
            refs={p:run_jobs(base,states[p]) for p in sorted(needed)}
            details=evaluate(checks,refs)
            unresolved=[dict(workflow=j['workflow'],job=j['job'],status=j['status'],unconfirmed_steps=j['unconfirmed_steps']) for j in details if j['status']!='executed']
            if unresolved:
                obs['jobs_needing_review']=unresolved
                continue
            records={p:dict(conclusion='success',url=r['url']) for p,r in refs.items()}
            new=dict(old,nearest_sha=sha,workflow_files=sorted(needed),examined=[dict(commit=sha,workflows=records)])
            archive(new,destination=dest/sha,job_pages=pages)
            save(dest/sha/'failed-job-history.json',failures)
            save(dest/sha/'job-execution.json',details)
            result.update(status='verified_executed_reference',reference=sha,failed_job_observations=len(details),workflow_files=sorted(needed),
                          proof=str((dest/sha/'ground-truth.json').relative_to(ROOT)))
            break
        else:
            result['status']='no_fully_exercised_reference_confirmed'
        save(dest/'search.json',result)
    except Exception as exc:
        result.update(status='incomplete_lookup',reason=str(exc))
        save(dest/'search.json',result)
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('ids',nargs='*');args=p.parse_args()
    rs=load(out/'job-execution-audit.json');old={r['id']:r for r in load(out/'nearest-joint-green.json')}
    work=[(r,old[r['id']]) for r in rs if r['id'] in old and ((r['id'] in args.ids) if args.ids else r['status'] in ('job_or_step_needs_review','broader_workflow_scope_needs_review'))]
    with ThreadPoolExecutor(4) as pool:result=list(pool.map(check,work))
    audits={r['id']:r for r in rs}
    current=[]
    for file in sorted((ROOT/'tasks').glob('*/exercised-reference/search.json')):
        data=load(file); row=audits.get(data['id'])
        if row and row['fault']==data['fault'] and row['reference']==data['previous_reference']:
            current.append(data)
    save(out/'exercised-reference-search.json',current)
    print(Counter(r['status'] for r in result),flush=True)
