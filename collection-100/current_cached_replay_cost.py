"""Prioritize image work with elapsed times from already cached successful Actions jobs."""
from collections import Counter
from datetime import datetime
from urllib.parse import urlencode

from collect import ROOT,load,save
from audit import cached

out=ROOT/'current-review'
rows=[]
reviewed={(r['fault'],r['success']) for r in load(out/'difficulty-decisions.json')}
short={(r['fault'],r['success']):r for r in load(out/'difficulty-shortlist.json') if r['stage']=='candidate_for_image_preflight'}
for path in sorted((out/'history').glob('*.json')):
    h=load(path)
    key=h['fault'],h['success']
    if h['decision'] not in ('existing_archive_for_scope_review','new_archive_for_scope_review') or key in reviewed or key not in short:
        continue
    fault=short[key]
    task=load(ROOT/'tasks'/h['task_id']/'task.json')
    repo=h['repository']
    meta=task['repository']
    if not meta.get('head_repository_id') or not meta.get('head_branch'):
        match=next((l for l in load(out/'local-leads.json') if l['parent']==key[0] and l['child']==key[1]),{})
        meta=match
    prefix=f'repos/{repo}/actions/runs'
    inventory=cached(prefix+'?'+urlencode(dict(head_sha=key[1],per_page=100,page=1)))
    if not inventory or len(inventory['workflow_runs'])!=inventory['total_count']:continue
    jobs=[]
    gaps=[]
    seen=set()
    for run in inventory['workflow_runs']:
        if (run.get('head_repository') or {}).get('id')!=meta.get('head_repository_id') or run['head_branch']!=meta.get('head_branch'):continue
        wf=run['path']
        if wf not in h['success_scope'] or run['conclusion']!='success':continue
        seen.add(wf)
        page=cached(prefix+f"/{run['id']}/jobs?per_page=100")
        if not page or len(page['jobs'])!=page['total_count'] or not page['jobs']:
            gaps.append(wf);continue
        for job in page['jobs']:
            if job['conclusion']!='success':continue
            a=datetime.fromisoformat(job['started_at'].replace('Z','+00:00'))
            b=datetime.fromisoformat(job['completed_at'].replace('Z','+00:00'))
            jobs.append(dict(workflow=wf,name=job['name'],seconds=int((b-a).total_seconds()),labels=job.get('labels',[])))
    if not jobs:continue
    gaps.extend(set(h['success_scope'])-seen)
    rows.append(dict(id=h['task_id'],repo=repo,fault=key[0],success=key[1],known_jobs=len(jobs),missing_workflows=sorted(set(gaps)),
                     max_seconds=max(j['seconds'] for j in jobs),total_job_seconds=sum(j['seconds'] for j in jobs),jobs=jobs,
                     target_count=len(fault['target_workflows']),program_files=fault['program_files']))
rows.sort(key=lambda r:(bool(r['missing_workflows']),r['total_job_seconds']))
save(out/'cached-replay-cost.json',rows)
for r in rows[:22]:print(r['repo'],r['fault'][:9],r['known_jobs'],len(r['missing_workflows']),r['max_seconds'],r['total_job_seconds'])
