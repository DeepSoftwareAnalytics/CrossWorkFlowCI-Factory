"""Check that the same failed jobs and steps actually ran successfully at each archived CI reference."""
from collections import Counter, defaultdict
import csv
from pathlib import Path
from collect import ROOT, load, save

out = ROOT/'recent-90d'
def errors_for(job):
    return {s['name'] for s in job.get('steps') or [] if s['conclusion']=='failure'}

def required(runs):
    checks=defaultdict(lambda:defaultdict(set))
    for run in runs:
        if run.get('conclusion')!='failure':
            continue
        path=run['workflow']
        for j in run['jobs']:
            if j['conclusion']=='failure':
                checks[path][j['name']].update(errors_for(j))
    return {p:{n:sorted(v) for n,v in jobs.items()} for p,jobs in checks.items()}

def evaluate(checks, states):
    items=[]
    for path,jobs in checks.items():
        latest=states.get(path,{})
        rows=latest.get('jobs',[])
        for name, failed in jobs.items():
            matches=[j for j in rows if j['name']==name]
            succeeded=[j for j in matches if j['conclusion']=='success']
            completed={s['name'] for j in succeeded for s in j.get('steps') or [] if s['conclusion']=='success'}
            missing=sorted(set(failed)-completed)
            if not latest:
                status='workflow_absent'
            elif latest.get('conclusion')!='success':
                status='workflow_did_not_succeed'
            elif not matches:
                status='job_name_absent'
            elif len(matches)>1:
                status='duplicate_job_name_needs_review'
            elif not succeeded:
                status='job_'+str(matches[0]['conclusion'])
            elif not failed:
                status='fault_step_identity_missing'
            elif missing:
                status='step_not_observed_passing'
            else:
                status='executed'
            items.append(dict(workflow=path,job=name,status=status,failed_steps=failed,
                              unconfirmed_steps=missing,reference_run=latest.get('id'),
                              reference_jobs=[j['id'] for j in matches]))
    return items

def verify_standard(row,a,full):
    name=row['id'];folder=ROOT/'tasks'/name;t=load(folder/'task.json');g=load(folder/'ground-truth.json')
    later=(full or {}).get('reference')
    if later:
        ref=folder/'full-scope-reference'/later/'ground-truth.json'
    elif a.get('status')=='earlier_joint_green_found' and (folder/'nearest-reference'/'ground-truth.json').exists():
        ref=folder/'nearest-reference'/'ground-truth.json'
    else:
        ref=folder/'ground-truth.json'
    data=load(ref)
    if 'states' in data:
        states={r['workflow']:r for r in t['workflow_runs'] if r['phase']=='repair'}
        assert all(data['states']['repair'][p]['id']==v['id'] for p,v in states.items())
    else:
        states={p:dict(v,conclusion='success') for p,v in data['runs'].items()}
    fault=t['commits']['fault']
    observations=[r for r in t['workflow_runs'] if r['phase']=='fault']
    # A narrower reference may predate a separately stored partial observation.
    # Only add intermediate evidence when its ordering is established in the archive.
    seq=[x['commit'] for x in a.get('examined',[])]
    if data['repair'] in seq:
        earlier=set(seq[:seq.index(data['repair'])])
    else:
        earlier=set()
    if data['repair']==t['commits']['repair'] and t['commits'].get('partial'):
        earlier.add(t['commits']['partial'])
    observations += [r for r in t['workflow_runs'] if r['phase']=='partial' and r['head_sha'] in earlier]
    for obs in folder.glob('intermediate/*/observation.json'):
        d=load(obs)
        if d['partial'] not in earlier and d['joint_green']!=data['repair']:
            continue
        for p,r in d['states'].items():
            if r['intermediate']!='failure':
                continue
            jobs=[dict(j,steps=[dict(name=s,conclusion='failure') for s in j['failed_steps']]) for j in r['jobs']]
            observations.append(dict(workflow=p,conclusion='failure',jobs=jobs))
    checks=required(observations)
    items=evaluate(checks,states)
    bad_scope=bool((full or {}).get('pending_reason') or
                   not later and (g['additional_fault_failures'] or g['fault_failures_without_later_green'] or g['any_failure_at_reference']))
    binding=a.get('status') in ('verified_nearest_observed_joint_green','earlier_joint_green_found')
    identity=folder/'pr-run-identity.json'
    if identity.is_file():binding=binding and load(identity)['verified']
    return dict(id=name,pr=row['pr'],fault=fault,reference=data['repair'],proof=str(ref.relative_to(ROOT)),
                required_jobs=checks,job_results=items,unresolved_broader_scope=bad_scope,branch_confirmed=binding,
                status=result_status(items,checks,bad_scope,binding))

def result_status(items,checks,scope,binding):
    if not binding:return 'pr_binding_needs_review'
    if any(x['status']!='executed' for x in items):return 'job_or_step_needs_review'
    if scope:return 'broader_workflow_scope_needs_review'
    if len(checks)<2:return 'second_failed_workflow_needs_evidence'
    return 'observed_jobs_and_steps_passed'

def verify_full(entry):
    p=ROOT/entry['materials'];d=load(p.parent/'episode.json')
    observations=[dict(r,workflow=w) for point in d['history'][:-1] for w,r in point['workflows'].items()]
    checks=required(observations)
    last=d['history'][-1];states={w:dict(r,id=r['run_id']) for w,r in last['workflows'].items()}
    items=evaluate(checks,states)
    return dict(id=entry['id'],pr=entry['pr'],fault=d['fault'],reference=last['commit'],
                proof=str((p.parent/'episode.json').relative_to(ROOT)),required_jobs=checks,job_results=items,
                unresolved_broader_scope=False,branch_confirmed=True,status=result_status(items,checks,False,True))

def recovered_reference(row):
    folder=ROOT/'tasks'/row['id']/'exercised-reference'
    search=folder/'search.json'
    if not search.is_file():return None
    doc=load(search)
    if doc['status']!='verified_executed_reference' or doc['fault']!=row['fault']:return None
    ref=folder/doc['reference']
    truth=load(ref/'ground-truth.json')
    assert truth['fault']==doc['fault'] and truth['repair']==doc['reference'] and truth['relationship']=='ahead'
    assert doc['observations'][-1]['commit']==truth['repair'] and not doc['observations'][-1]['missing_or_non_green']
    history=load(ref/'failed-job-history.json')
    observed={obs['commit'] for obs in doc['observations'][:-1]}
    assert history and all(f['commit'] in observed for f in history)
    expected=required(history)
    states={p:dict(v,conclusion='success') for p,v in truth['runs'].items()}
    items=evaluate(expected,states)
    assert set(expected)<=set(states) and len(expected)>=2
    assert items and all(j['status']=='executed' for j in items) and items==load(ref/'job-execution.json')
    return dict(reference=truth['repair'],proof=str((ref/'ground-truth.json').relative_to(ROOT)),
                workflows=sorted(states),checked_failed_jobs=len(items))
    
def main():
    rows=list(csv.DictReader((out/'catalog.csv').open()));nearest={r['id']:r for r in load(out/'nearest-joint-green.json')}
    full={r['id']:r for r in load(out/'full-scope-references.json')}
    result=[verify_standard(r,nearest[r['id']],full.get(r['id'])) for r in rows]
    supplement=load(out/'combined-manifest.json')['supplemental_candidates']
    result.extend(verify_full(r) for r in supplement)
    assert len({r['pr'].casefold() for r in result})==len(result)
    for row in result:
        supplement=recovered_reference(row) if row['branch_confirmed'] else None
        if supplement:row['full_history_exercised_reference']=supplement
    save(out/'job-execution-audit.json',result)
    counts=Counter(r['status'] for r in result)
    skipped=sum(any(j['status']=='job_skipped' for j in r['job_results']) for r in result)
    save(out/'job-execution-summary.json',dict(candidates=len(result),by_status=counts,references_with_a_skipped_previously_failed_job=skipped,
              with_extended_history_proof=sum('full_history_exercised_reference' in r for r in result),
              with_observed_failed_jobs_passing_at_a_reference=sum(r['status']=='observed_jobs_and_steps_passed' or 'full_history_exercised_reference' in r for r in result),
              scope='Checks named jobs and failing steps captured in the stored failure observations. Changes of job or step name require inspection. Local stability, causal attribution and unobserved PR jobs are evaluated separately.'))
    print(dict(counts),'skipped',skipped,flush=True)
if __name__=='__main__':main()
