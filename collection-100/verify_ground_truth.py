"""Check PR membership, chronology, GitHub results and executed jobs for each reference commit."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from collect import ROOT, H, load,save,api

from pr_identity import binding,confirmed

def snapshot(r,side,pr=None):
    d=ROOT/'tasks'/r['id'];t=load(d/'task.json');slug=r['repo'];sha=r[side]
    if r.get('track')!='commit_pair' and pr is None and r.get('pr'):pr=api(f"repos/{slug}/pulls/{r['pr'].rsplit('/',1)[1]}")
    paths={}
    for run in t['workflow_runs']:
        if run['phase']!=side:continue
        pair=r.get('track')=='commit_pair'
        from collect import run_metadata
        orig=(run_metadata(r,run['id'],('head_branch','head_repository','head_sha','path','status','conclusion'))
              if pair else api(f'repos/{slug}/actions/runs/{run["id"]}'))
        if pair:
            matches_origin=bool(orig and orig.get('head_branch')==r['head_branch'] and
                                (orig.get('head_repository') or {}).get('id')==r['head_repository_id'])
        else:
            matches_origin=binding(orig,pr) in confirmed
        belongs=bool(matches_origin and orig['head_sha']==sha and orig['path']==run['workflow']
                     and orig['status']=='completed' and orig['conclusion']==run['conclusion'])
        jobs=run['jobs']
        passed=[j['name'] for j in jobs if j['conclusion']=='success' and any(s.get('conclusion')=='success' for s in j['steps'] or [])]
        failed=[{'name':j['name'],'steps':[s['name'] for s in j['steps'] or [] if s['conclusion']=='failure']} for j in jobs if j['conclusion']=='failure']
        paths[run['workflow']]=dict(url=run['url'],id=run['id'],conclusion=run['conclusion'],head_and_pr_match=belongs,executed_green_jobs=len(passed),failed_jobs=failed,
            job_inventory_complete=run['jobs_complete'])
    return paths

def remote_runs(row,side,pr=None):
    slug=row['repo'];sha=row[side];i=1;allruns=[]
    if row.get('track')=='commit_pair':
        from commit_pairs import inventory
        runs=inventory(row,sha)
        return [{k:r[k] for k in ('id','path','conclusion','html_url','event')} for r in runs], True
    if pr is None:pr=api('repos/'+slug+'/pulls/'+row['pr'].rsplit('/',1)[1])
    while True:
        query=f'repos/{slug}/actions/runs?head_sha={sha}&event=pull_request&per_page=100&page={i}'
        page=api(query)
        if not page or 'workflow_runs' not in page:return allruns,False
        for r in page['workflow_runs']:
            if r.get('head_sha')==sha and binding(r,pr) in confirmed:
                allruns.append({k:r[k] for k in ['id','path','conclusion','html_url']})
        if len(page['workflow_runs'])<100:return allruns,True
        i+=1

def check(row):
    slug=row['repo'];number=row['pr'].rsplit('/',1)[1] if row.get('pr') else None;base=f'repos/{slug}'
    p=api(base+'/pulls/'+number) if number and row.get('track')!='commit_pair' else {}
    pair=row.get('track')=='commit_pair'
    commits=set();page=1
    while not pair:
        endpoint=base+'/pulls/'+number+'/commits?per_page=100'+(f'&page={page}' if page>1 else '')
        cs=api(endpoint)
        if not isinstance(cs,list):break
        commits.update(x['sha'] for x in cs)
        if len(cs)<100:break
        page+=1
    a,b=row['fault'],row['repair'];comparison=api(f'{base}/compare/{a}...{b}?per_page=1')
    forward=bool(comparison.get('status')=='ahead' and comparison.get('merge_base_commit',{}).get('sha')==a and comparison.get('ahead_by',0)>0)
    force=None
    if not forward and row.get('native_episode'):
        fp=ROOT.parent/row['native_episode']/'force-push-events.json'
        if fp.is_file():force=load(fp)
    states={s:snapshot(row,s,p) for s in ('fault','repair')}
    if row.get('partial'):states['partial']=snapshot(row,'partial',p)
    from replay_scope import exclusions, excluded
    units=exclusions(ROOT/'tasks'/row['id'],row,target_faults=True)
    faults={k:v for k,v in states['fault'].items() if not excluded(units,k)}
    repairs={k:v for k,v in states['repair'].items() if not excluded(units,k)}
    selected=set(faults)
    evidence=[k for k,v in repairs.items() if v['conclusion']=='success' and v['head_and_pr_match'] and v['executed_green_jobs']>0 and v['job_inventory_complete']]
    onpr=bool(p.get('merged_at') and b in commits and (a in commits or force))
    historical=bool((pair or onpr) and (forward or force) and selected==set(evidence) and len(evidence)>=2 and all(v['head_and_pr_match'] for v in faults.values()) and any(v['failed_jobs'] for v in faults.values()))
    allruns={};full={}
    for s in ('fault','repair'):
        allruns[s],full[s]=remote_runs(row,s,p)
    initial_bad={r['path'] for r in allruns['fault'] if r['conclusion']=='failure'}
    final_green={r['path'] for r in allruns['repair'] if r['conclusion']=='success'}
    final_red={r['path'] for r in allruns['repair'] if r['conclusion']=='failure'}
    bad_paths=set(k for st in ('fault','partial') for k,v in states.get(st,{}).items() if v['conclusion']=='failure' and v['head_and_pr_match'] and any(j['steps'] for j in v['failed_jobs']))
    rec=dict(track=row.get('track','multi_repair'),id=row['id'],pr=row['pr'],fault=a,repair=b,pr_merged=bool(p.get('merged_at')),fault_in_pr_commits=a in commits,repair_in_pr_commits=b in commits,ancestral=forward,intervening_commits=comparison.get('ahead_by'),force_push_proof=force,states=states,verified_passing_reference_for_selected_workflows=historical,
        failing_workflows_with_job_evidence=sorted(bad_paths),selected_workflows=len(selected),history_exempt_workflows=sorted(set(states['fault'])-selected),
        all_pr_runs=allruns,all_runs_inventoried=all(full.values()),additional_fault_failures=sorted(initial_bad-selected),fault_failures_without_later_green=sorted(initial_bad-final_green),any_failure_at_reference=sorted(final_red),verified_local_stability=row['stable'],difficulty=row['difficulty'])
    if not pair and p.get('head', {}).get('repo') and p['head'].get('ref'):
        from commit_pairs import inventory
        lead = dict(repo=slug, head_repository_id=p['head']['repo']['id'], head_branch=p['head']['ref'])
        rec['repository_runs'] = {
            side: [{k: run.get(k) for k in ('id','path','event','run_attempt','conclusion','html_url')}
                   for run in inventory(lead, row[side])] for side in ('fault','repair')}
    if pair:
        rec['repository_runs'] = allruns
        rec.update(event=row['event'],head_branch=row['head_branch'],head_repository_id=row['head_repository_id'],fault_in_pr_commits=None,repair_in_pr_commits=None)
    save(ROOT/'tasks'/row['id']/'ground-truth.json',rec);return rec
if __name__=='__main__':
    rows=load(ROOT/'selection.json')
    with ThreadPoolExecutor(10) as pool:results=list(pool.map(check,rows))
    print('Ground truths:',sum(x['verified_passing_reference_for_selected_workflows'] for x in results),'/',len(results),flush=True)
