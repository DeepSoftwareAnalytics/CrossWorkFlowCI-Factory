"""Publish current candidates whose fault, intermediate and repair runs fall inside a rolling 90-day window."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from datetime import datetime,timezone,timedelta
from pathlib import Path
import csv,json,os
from collect import ROOT,api,load,save
def inspect(pair):
    r,window=pair
    folder=ROOT/'tasks'/r['id'];d=load(folder/'task.json');g=load(folder/'ground-truth.json')
    starts=[]
    for v in d['workflow_runs']:
        run=api('repos/'+r['repo']+'/actions/runs/'+str(v['id']))
        if not run or not run.get('created_at'):return None
        t=datetime.fromisoformat(run['created_at'].replace('Z','+00:00'))
        if t<window[0] or t>window[1]:return None
        starts.append(t)
    selected={x['id'] for x in d['workflow_runs'] if x['phase']=='fault' and x['conclusion']=='failure'}
    failedlogs=[x for x in d['execution_logs'] if x.get('source') in ('github_failed_job','github_run_archive') and x.get('run_id') in selected and (folder/x['file']).is_file() and (folder/x['file']).stat().st_size>0]
    date=lambda v:v.isoformat(timespec='seconds')
    return dict(id=d['id'],repo=r['repo'],pr=r['pr'],stars=r['stars'],earliest_run=date(min(starts)),latest_run=date(max(starts)),workflows=len(g['states']['repair']),with_github_fault_log=bool(failedlogs),all_selected_failed_runs_have_log=(bool(selected) and selected<={x['run_id'] for x in failedlogs}),ground_truth=d['ground_truth']['verified_later_success_for_listed_workflows'],local_stability=d['local_stability'],difficulty=d['difficulty'],formally_accepted=d['formally_accepted'])
def write():
    rows=load(ROOT/'selection.json')
    extra=ROOT/'recent-90d'/'additional-selection.json'
    if extra.exists():rows=list({r['id']:r for r in rows+load(extra)}.values())
    end=datetime.now(timezone.utc);window=(end-timedelta(days=90),end)
    with ThreadPoolExecutor(8) as pool:ds=[x for x in pool.map(inspect,[(r,window) for r in rows]) if x]
    ds.sort(key=lambda x:(not x['all_selected_failed_runs_have_log'],-x['workflows'],x['id']))
    out=ROOT/'recent-90d';out.mkdir(exist_ok=True)
    with (out/'catalog.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(ds[0]));w.writeheader();w.writerows(ds)
    with (out/'repair-inputs.jsonl').open('w') as f:
        for row in ds:
            p=ROOT/'tasks'/row['id'];d=load(p/'task.json')
            def ref(path):return os.path.relpath(p/path,out)
            runs=[r for r in d['workflow_runs'] if r['phase']=='fault']
            failed={r['id'] for r in runs if r['conclusion']=='failure'}
            logs=[ref(x['file']) for x in d['execution_logs'] if x.get('run_id') in failed]
            f.write(json.dumps(dict(id=d['id'],repository=row['repo'],sha_fail=d['commits']['fault'],
                workflow_configs={k:ref(v) for k,v in d['workflows']['fault'].items()},
                failed_jobs=[dict(workflow=r['workflow'],job=j['name'],failed_steps=[s['name'] for s in j['steps'] or [] if s.get('conclusion')=='failure']) for r in runs for j in r['jobs'] if j['conclusion']=='failure'],execution_logs=logs),ensure_ascii=False)+'\n')
    summary=dict(window_start=window[0].isoformat(),window_end=end.isoformat(),stars_rule='>100',recent_candidate_count=len(ds),repositories=len({x['repo'] for x in ds}),with_upstream_failure_log=sum(x['with_github_fault_log'] for x in ds),with_logs_for_all_selected_failing_runs=sum(x['all_selected_failed_runs_have_log'] for x in ds),with_verified_reference=sum(x['ground_truth'] for x in ds),local_stable=sum(x['local_stability']=='verified' for x in ds),formal=sum(x['formally_accepted'] for x in ds))
    save(out/'summary.json',summary);print(summary,flush=True)
if __name__=='__main__':write()
