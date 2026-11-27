"""Triage hardware requirements from the actual jobs for the same-branch fault and ground-truth runs."""
from collections import Counter
from datetime import datetime
from early_screen import coverage_with_steps
from audit import REST
import csv
import re
from collect import ROOT,load,save,api
from replay_scope import exclusions, excluded as exempt
from workflow_status_gates import status_gates

def platform(job):
    labels=' '.join(job.get('labels') or []).lower()
    if re.search(r'windows|win32|windowsserver',labels):return 'windows'
    if re.search(r'macos|macosx|darwin',labels):return 'macos'
    if re.search(r'arm64|aarch64|ubuntu.*-arm\b',labels):return 'arm64'
    if re.search(r'ubuntu|linux',labels):return 'linux'
    return 'unverified'

def linux_scope(task, ground, *, fetch_missing=False):
    """Use complete historical job inventories, including passing sibling workflows."""
    archived = {r['id']: r for r in task['workflow_runs']}
    units=exclusions(ROOT/'tasks'/str(task['repository'].get('id','')),ground)
    platforms = set()
    missing = []
    slug = task['repository']['repo'].replace('/','--')
    for phase in ('fault','repair'):
        for run in ground['all_pr_runs'].get(phase,[]):
            if run['conclusion'] == 'skipped' or exempt(units,run['path']):
                continue
            rid = run['id']
            stored = archived.get(rid,{})
            jobs = {j['id']:j for j in stored.get('jobs',[])}
            complete = stored.get('jobs_complete') is True
            stem = f'repos--{slug}--actions--runs--{rid}--jobs__per_page=100'
            page = 1
            while not complete:
                suffixes = ['','&page=1'] if page==1 else [f'&page={page}']
                path = next((p for suffix in suffixes if (p:=REST/(stem+suffix+'.json')).is_file()),None)
                if path:
                    data = load(path)
                elif fetch_missing:
                    suffix = '' if page==1 else f'&page={page}'
                    data = api(f"repos/{task['repository']['repo']}/actions/runs/{rid}/jobs?per_page=100"+suffix)
                else:
                    break
                if 'jobs' not in data or 'total_count' not in data:
                    break
                jobs.update((j['id'],j) for j in data['jobs'])
                complete = len(jobs)==data['total_count']
                if not data['jobs'] or page*100>=data['total_count']:
                    break
                page += 1
            if not complete or (not jobs and run['conclusion'] in ('failure','success')):
                missing.append(rid)
            for job in jobs.values():
                if job['conclusion']=='skipped' or exempt(units,run['path'],job.get('name')):
                    continue
                os_label = platform(job)
                if os_label in ('windows','macos'):
                    return 'excluded_non_linux', f"{run['path']} (run {rid}) requires {os_label}"
                platforms.add(os_label)
    if missing or 'unverified' in platforms or not platforms:
        return 'platform_unverified', 'Incomplete job/platform evidence; missing runs: '+str(sorted(set(missing)))
    if 'arm64' in platforms:
        return 'deferred_platform', 'ARM64 runner required; check OS and Linux runner architecture'
    return 'linux', 'Complete Linux job inventory'

def inventory():
    out=ROOT/'recent-90d';audit={x['id']:x for x in load(out/'nearest-joint-green.json')}
    partial={x['id']:x for x in load(out/'historical-partial-fixes.json')}
    hold=load(out/'causal-review.json');results=[]
    exercised={x['id']:x for x in load(out/'job-execution-audit.json')}
    for r in csv.DictReader((out/'catalog.csv').open()):
        name=r['id'];a=audit[name]
        if not a.get('nearest_sha'):continue
        p=ROOT/'tasks'/name;t=load(p/'task.json')
        fault=[w for w in t['workflow_runs'] if w['phase']=='fault'];ref=[w for w in t['workflow_runs'] if w['phase']=='repair']
        if a['nearest_sha']!=t['commits']['repair']:
            nearest=load(p/'nearest-reference/ground-truth.json')
            ref=[]
            for wf,w in nearest['runs'].items():
                js=[];page=1
                while True:
                    data=api('repos/'+r['repo']+f"/actions/runs/{w['id']}/jobs?per_page=100&page={page}")
                    js.extend(data['jobs'])
                    if len(data['jobs'])<100:break
                    page+=1
                ref.append(dict(id=w['id'],jobs=js,workflow=wf))
        phases={};partial_run=False
        for side,runs in [('fault',fault),('reference',ref)]:
            jobs=[j for w in runs for j in w['jobs'] if j['conclusion']!='skipped']
            c=Counter(platform(j) for j in jobs)
            partial_run|=any(j['conclusion'] not in ('success','failure') for j in jobs)
            phases[side]=dict(jobs=len(jobs),platforms=c,runs=[w['id'] for w in runs])
        labels=set(phases['fault']['platforms'])|set(phases['reference']['platforms'])
        g=t['ground_truth']
        different_steps={s['name'] for w in fault for j in w['jobs'] if j['conclusion']=='failure' for s in j['steps'] if s['conclusion']=='failure'}
        observed=exercised[name]
        exercised_ref=observed['status']=='observed_jobs_and_steps_passed' and observed['reference']==a['nearest_sha']
        gates=status_gates(p,t)
        validations=sorted(set(a['workflow_files'])-set(gates))
        results.append(dict(exercised_reference=exercised_ref,reference_commit=a['nearest_sha'],primary_workflows=validations,
                local_stability=t['local_stability'],difficulty=t['difficulty'],id=name,pr=r['pr'],repo=r['repo'],language=t['repository']['language'],workflow_files=int(r['workflows']),eight_materials=all(v=='present' for v in coverage_with_steps(t).values()),phase_inventory=phases,
                linux_only=labels=={'linux'},interrupted_jobs=partial_run,history_has_mixed_outcomes=name in partial,causality_hold=name in hold,
                all_fault_failures_covered_at_original_reference=g['all_initial_failed_workflows_covered'],fault_step_names=sorted(different_steps)))
    save(out/'runner-inventory.json',results)
    publish_queue(results)

def observed_seconds(row):
    """Sum historical running time across both endpoints. Avoid network requests to estimate cost."""
    seconds=0
    for phase in row['phase_inventory'].values():
        for run_id in phase['runs']:
            prefix='repos--'+row['repo'].replace('/','--')+'--actions--runs--'+str(run_id)+'--jobs__per_page=100'
            page=1
            while True:
                options=['','&page=1'] if page==1 else [f'&page={page}']
                paths=[REST/(prefix+suffix+'.json') for suffix in options]
                path=next((p for p in paths if p.exists()),None)
                if not path:
                    return None
                data=load(path)
                if not data.get('jobs'):
                    return None
                for job in data['jobs']:
                    if job['conclusion']=='skipped':
                        continue
                    if not job.get('completed_at') or not job.get('started_at'):
                        return None
                    elapsed=(datetime.fromisoformat(job['completed_at'].replace('Z','+00:00'))-datetime.fromisoformat(job['started_at'].replace('Z','+00:00'))).total_seconds()
                    if elapsed < 0:
                        return None
                    seconds+=elapsed
                if page*100 >= data['total_count']:
                    break
                page+=1
    return int(seconds)

def publish_queue(results):
    out=ROOT/'recent-90d'
    pool=[]; counts=Counter()
    for row in results:
        if not (row['exercised_reference'] and len(row['primary_workflows'])>=2 and row['local_stability']!='verified'
                and row['linux_only'] and not row['causality_hold'] and not row['interrupted_jobs']
                and row['all_fault_failures_covered_at_original_reference']):
            continue
        from pr_scope import changed_files,size_status
        if size_status(changed_files(row['pr']))!='eligible':
            counts['pr_size_excluded_or_unknown']+=1
            continue
        task=load(ROOT/'tasks'/row['id']/'task.json')
        if not all(value=='present' for value in coverage_with_steps(task).values()):
            counts['incomplete_materials']+=1
            continue
        if task['ground_truth'].get('additional_workflows_failing_at_reference') and row['reference_commit']==task['commits']['repair']:
            counts['reference_has_red']+=1
            continue
        seconds=observed_seconds(row)
        pool.append(dict(row,eight_materials=True,observed_job_seconds=seconds))
    pool.sort(key=lambda r:(not r['history_has_mixed_outcomes'],-len(r['primary_workflows']),r['observed_job_seconds'] is None,r['observed_job_seconds']))
    save(out/'linux-review-queue.json',pool)
    save(out/'replay-cost-summary.json',dict(estimated_from='selected fault and reference jobs',queued=len(pool),deferred=counts))
    print('low-cost replay candidates',len(pool),dict(counts))

if __name__=='__main__':
    import sys
    if sys.argv[1:]==['--cached']:
        publish_queue(load(ROOT/'recent-90d/runner-inventory.json'))
    else:
        inventory()
