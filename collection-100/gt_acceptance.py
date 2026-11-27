"""Require source materials and our own patched replay for the full PR CI scope."""
from collections import Counter
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import subprocess

import yaml
from collect import ROOT, load
from replay_scope import exclusions, excluded as exempt, retained_failures

MATERIALS = ('repository','workflows','commits','developer_patch','execution_logs','jobs_steps','execution_counts')


def material_gaps(folder, task):
    gaps = {key for key in MATERIALS if task.get('coverage',{}).get(key) != 'present'}
    repository = task.get('repository',{})
    fields=('repo','event','head_branch','head_repository_id','stars','pair_changed_files') if 'pair_changed_files' in repository else ('repo','stars')
    if not all(repository.get(k) for k in fields):
        gaps.add('repository')
    for side in ('fault','repair'):
        configs = task.get('workflows',{}).get(side,{})
        if not configs or any(not (folder / file).is_file() for file in configs.values()):
            gaps.add('workflows')
    if not (folder/'developer-fix.patch').is_file():
        gaps.add('developer_patch')
    if not all(task.get('commits',{}).get(k) for k in ('fault','repair')):
        gaps.add('commits')
    logged = {log.get('run_id') for log in task.get('execution_logs',[])
              if log['source'] in ('github_failed_job','github_run_archive') and (folder/log['file']).is_file()
              and (folder/log['file']).stat().st_size}
    for run in task.get('workflow_runs',[]):
        if not run.get('jobs_complete') or not run.get('jobs') or any(
                not job.get('steps') for job in run['jobs'] if job['conclusion'] in ('success','failure')):
            gaps.add('jobs_steps')
        counts = task.get('execution_counts',{}).get(str(run['id']),{})
        steps=[step for j in run['jobs'] for step in j.get('steps') or []]
        totals=dict(jobs=len(run['jobs']),steps=len(steps),
                    failed_jobs=sum(j['conclusion']=='failure' for j in run['jobs']),
                    failed_steps=sum(step.get('conclusion')=='failure' for step in steps))
        if not counts.get('complete') or any(counts.get(k)!=v for k,v in totals.items()):
            gaps.add('execution_counts')
        if run['conclusion']=='failure':
            if run['id'] not in logged:
                gaps.add('original_failure_log')
            if not any(j.get('conclusion')=='failure' and any(
                    s.get('name') and s.get('conclusion')=='failure' for s in j.get('steps') or []) for j in run['jobs']):
                gaps.add('failed_step')
    return sorted(gaps)


@lru_cache(maxsize=128)
def definitions(source, sha):
    def git(*args):
        return subprocess.check_output(['git','-C',str(source),*args],stderr=subprocess.PIPE,timeout=30)
    paths = git('ls-tree','-z','--name-only',sha+':.github/workflows').decode().split('\0')
    result = {}
    for name in paths:
        if name.endswith(('.yml','.yaml')):
            path = '.github/workflows/'+name
            data = yaml.load(git('show',sha+':'+path),Loader=yaml.BaseLoader)
            if not isinstance(data,dict) or 'on' not in data or not isinstance(data.get('jobs'),dict):
                raise ValueError('Unresolved workflow configuration: '+path)
            result[path]=data
    if not result:
        raise ValueError('No workflow files in tree '+sha)
    return result


def events(config):
    value = config['on']
    if isinstance(value,dict): return set(value)
    if isinstance(value,list): return set(value)
    return {value}


def scope_for_tree(configs, runs, event='pull_request'):
    """Mark potentially applicable but unobserved PR triggers for review, never silently omit them."""
    observed_events={r['event'] for r in runs if r.get('event')} or {event}
    applicable=observed_events | {'workflow_run'}
    if 'pull_request' in observed_events:applicable.add('pull_request_target')
    seen = {r['path'] for r in runs if r['conclusion'] in ('success','failure')}
    unresolved = set()
    excluded = {}
    for path,config in configs.items():
        if path in seen: continue
        triggers = events(config)
        if triggers & applicable:
            unresolved.add(path)
        elif any(job.get('uses')=='./'+path for wf in configs.values() for job in wf['jobs'].values()):
            unresolved.add(path)
        else:
            excluded[path]=sorted(triggers)
    unresolved.update(seen-configs.keys())
    return seen,unresolved,excluded


def reviewed_hosted_service(ref, path, sha, configs, runs):
    """Check an observed service run against its archived GitHub run and job records."""
    if path in configs or path != 'dynamic/agents/copilot-pull-request-reviewer':
        return False
    rows = [r for r in runs if r['path'] == path]
    if len(rows) != 1 or rows[0].get('event') != 'dynamic' or rows[0]['conclusion'] != 'success':
        return False
    evidence = load(ref)
    run = evidence.get('run', {})
    jobs = evidence.get('jobs', [])
    if (run.get('head_sha') != sha or run.get('status') != 'completed' or
            run.get('name') != 'Running Copilot Code Review' or
            any(run.get(k) != rows[0].get(k) for k in ('id', 'path', 'event', 'conclusion', 'html_url'))):
        return False
    return (evidence.get('total_count') == len(jobs) == 1 and
            jobs[0].get('name') == 'copilot-pull-request-reviewer' and
            jobs[0].get('conclusion') == 'success' and
            any(step.get('name') == 'Prepare Copilot (Linux)' and step.get('conclusion') == 'success'
                for step in jobs[0].get('steps', [])))


def apply_scope_review(folder, phase, sha, unresolved, required, excluded, job_names, configs, runs):
    # Conditional PR, reusable and downstream workflows can require event inputs or matrix expansion.
    # A historical green conclusion cannot supply a patched execution result here.
    file=folder/'full-ci-scope.json'
    if not file.exists():return
    block=load(file).get(phase,{})
    if block.get('commit')!=sha:return
    for path,claim in block.get('workflows',{}).items():
        if path not in (unresolved | required) or not claim.get('reason'):continue
        evidence=claim.get('evidence',{})
        ref=(folder/evidence.get('file','')).resolve()
        if not ref.is_relative_to(ROOT.parent.resolve()) or not matches_hash(ref,evidence.get('sha256')):continue
        if claim.get('decision') == 'external_hosted_service':
            if not reviewed_hosted_service(ref, path, sha, configs, runs):
                continue
            required.discard(path)
            excluded[path] = dict(reason=claim['reason'], evidence=evidence)
        elif claim.get('decision')=='not_applicable':
            if path in required:continue
            excluded[path]=dict(reason=claim['reason'],evidence=evidence)
        elif claim.get('decision')=='required':
            names=claim.get('required_jobs')
            if not isinstance(names,list) or not names or not all(isinstance(n,str) and n for n in names):continue
            required.add(path)
            job_names.setdefault(path,set()).update(names)
        else:
            continue
        unresolved.discard(path)


def original_jobs(task, ground, paths, *, repository_runs=None):
    from audit import REST
    stored = {r['id']:r for r in task['workflow_runs']}
    needed = {path:set() for path in paths}
    incomplete = set()
    slug = task['repository']['repo'].replace('/','--')
    for phase in ('fault','repair'):
        for r in (repository_runs or ground['all_pr_runs'])[phase]:
            path = r['path']
            if path not in needed or r['conclusion'] not in ('failure','success'):continue
            run=stored.get(r['id'],{})
            jobs=run.get('jobs',[])
            if not run.get('jobs_complete'):
                stem=f"repos--{slug}--actions--runs--{r['id']}--jobs__per_page=100"
                jobs=[]; page=1
                while True:
                    suffixes = ('.json','&page=1.json') if page==1 else (f'&page={page}.json',)
                    file=next((REST/(stem+s) for s in suffixes if (REST/(stem+s)).exists()),None)
                    if file is None:
                        incomplete.add(path);break
                    data=load(file); jobs.extend(data['jobs'])
                    if len(jobs)==data['total_count']:break
                    if not data['jobs'] or page*100>=data['total_count']:
                        incomplete.add(path);break
                    page+=1
            if phase == 'repair' and not any(job.get('conclusion') == 'success' and any(
                    step.get('conclusion') == 'success' for step in job.get('steps') or [])
                    for job in jobs):
                incomplete.add(path)
            # Retain matrix multiplicity if names collide rather than treating one execution as several.
            names=[j['name'] for j in jobs if j.get('conclusion')!='skipped']
            if not names or any(count>1 for count in Counter(names).values()):
                incomplete.add(path)
            if path in needed:needed[path].update(names)
    return needed,incomplete


def logged(folder, run):
    if not isinstance(run,dict) or run.get('outcome')!='success':return False
    log=run.get('log')
    if not isinstance(log,str):return False
    file=(folder/log).resolve()
    return (file.is_relative_to(folder.resolve()) and file.is_file() and file.stat().st_size>0
            and hashlib.sha256(file.read_bytes()).hexdigest()==run.get('log_sha256'))


def verified_workflows(folder, entry, configs, needed):
    evidence=ROOT.parent/entry['evidence']
    record=load(evidence)
    verified=set()
    if evidence.name=='developer-replay.json':
        for path,run in record.get('workflows',{}).items():
            if path not in needed or not logged(folder,run):continue
            jobs=run.get('jobs',{})
            if (needed[path] and set(jobs)==needed[path]
                    and all(logged(folder,j) for j in jobs.values())):
                verified.add(path)
            elif simple_job(configs.get(path,{}),needed[path]):
                verified.add(path)
    elif evidence.name=='results.json' and evidence.parent.parent.name=='reference-scores':
        # Native fixed runner runs one complete non-matrix workflow in one container.
        for trial in record:
            name=trial['workflow']
            path='.github/workflows/'+name+'.yml'
            if path not in needed or not simple_job(configs.get(path,{}),needed[path]):continue
            log=evidence.parent/trial.get('log',f"bad-{name}-{trial['trial']}.log")
            if not log.resolve().is_relative_to(evidence.parent.resolve()):continue
            if log.is_file() and log.read_text().splitlines()[-1:]==['WORKFLOW_RESULT {"outcome": "success"}']:
                verified.add(path)
    elif evidence.name=='stability.json' and record.get('job_repeats'):
        # replay_evidence already checked the checkout, patch-equivalence, each trial and both hashes.
        by_run={r['id']:r['path'] for r in load(folder/'ground-truth.json')['all_pr_runs']['repair']}
        local={p:set() for p in needed}
        for job in record['job_repeats'].values():
            original=job['historical']['repair']
            path=by_run.get(original['run'])
            if path not in needed or not job['trials'].get('patched'):continue
            # The GitHub archive escapes characters in file names. Only an unambiguous match is usable.
            member=original['member'].split('_',1)[-1].removesuffix('.txt')
            matches=[j for j in needed[path] if j.replace('>','').replace('*','')==member]
            if len(matches)==1:local[path].add(matches[0])
        verified.update(p for p in needed if needed[p] and local[p]==needed[p])
    elif evidence.name=='score.json' and record.get('records') and record.get('verdict')=='passed':
        # Camel uses separate patch-bound receipts for Maven, documentation and ancillary workflows.
        for item in record['records']:
            result=evidence.parent/item['result']
            if not matches_hash(result,item['sha256']):continue
            row=load(result)
            if row.get('state')!='candidate' or row.get('patch_sha256')!=entry['patch_sha256']:continue
            if row.get('checkout')!=record.get('source_checkout') or item.get('tree')!=record.get('tree'):continue
            for path,state in item['checks'].items():
                if state!='passed' or len(needed.get(path,()))!=1:continue
                ancillary=row.get('workflows',{}).get(Path(path).name)
                if ancillary is not None:
                    if ancillary.get('matched') and ancillary.get('exit')==0 and matches_hash(
                            result.parent/(Path(path).name+'.log'),ancillary['log_sha256']):
                        verified.add(path)
                elif row.get('local_exit',row.get('exit'))==0 and matches_hash(
                        result.parent/'run.log',row['local_log_sha256']):
                    verified.add(path)
    elif evidence.name=='score.json' and record.get('all_workflows_passed') and record.get('jobs'):
        by_run={r['id']:r['path'] for r in load(folder/'ground-truth.json')['all_pr_runs']['repair']}
        local={p:set() for p in needed}
        for result in evidence.parent.glob('*/*/result.json'):
            row=load(result)
            if (row.get('side')!='candidate' or row.get('exit')!=0 or row.get('patch_sha256')!=entry['patch_sha256']
                    or not matches_hash(result.parent/'run.log',row.get('local_log_sha256'))):continue
            path=by_run.get(row.get('original_run'))
            if path in local:
                # GitHub job log filenames flatten reusable-workflow names and strip punctuation.
                member=row.get('original_member','').partition('_')[2].removesuffix('.txt')
                matches=[j for j in needed[path] if j.replace('*','')==row['job'] or
                         (row.get('matched') and j.replace('/','_').replace(':','').replace('*','')==member)]
                if len(matches)==1:local[path].add(matches[0])
        verified.update(p for p in needed if needed[p] and local[p]==needed[p])
    return verified


def matches_hash(file, sha):
    return bool(sha and file.is_file() and file.stat().st_size and hashlib.sha256(file.read_bytes()).hexdigest()==sha)


def simple_job(config, expected):
    jobs=list(config.get('jobs',{}).values())
    return len(expected)==1 and len(jobs)==1 and 'uses' not in jobs[0] and 'matrix' not in jobs[0].get('strategy',{})


def review(folder, entry):
    from audit_patch_scope import source_for
    task=load(folder/'task.json');ground=load(folder/'ground-truth.json')
    report=dict(id=folder.name,pr=entry['pr'],fault=entry['fault'],repair=entry['repair'],
                patch_sha256=entry['patch_sha256'],local_evidence=entry['evidence'],
                material_gaps=material_gaps(folder,task),status='incomplete')
    source=source_for(entry['repo'],entry['fault'])
    if source is None:return dict(report,reason='Source tree unavailable')
    try:
        application=load(folder/'developer-applicability.json')
        repair_tree=subprocess.check_output(['git','-C',str(source),'rev-parse',entry['repair']+'^{tree}'],
                                             text=True,timeout=15).strip()
        if (application.get('fault'),application.get('patch_sha256'),application.get('patched_tree')) != (
                entry['fault'],entry['patch_sha256'],repair_tree):
            return dict(report,reason='Applied GT tree not verified against the workflow inventory')
        changed = subprocess.check_output(['git','-C',str(source),'diff','--no-renames','--name-only','-z',
                                           entry['fault'],entry['repair'],'--',':(glob).github/workflows/*.yml',
                                           ':(glob).github/workflows/*.yaml'],timeout=15)
        if changed:
            return dict(report,status='excluded_workflow_change',reason=changed.rstrip(b'\0').replace(b'\0', b', ').decode(errors='replace'))
        fault=definitions(source,entry['fault']);repair=definitions(source,entry['repair'])
        from commit_pairs import repair_gaps
        if not ground.get('all_runs_inventoried'):
            return dict(report,reason='Incomplete historical run inventory')
        repository_runs = ground.get('repository_runs')
        if repository_runs is None:
            if ground.get('track') != 'commit_pair' or not task['repository'].get('all_events'):
                return dict(report,reason='All-event repository inventory required; PR-only history is insufficient')
            repository_runs = ground['all_pr_runs']
        histories = {}
        for phase in ('fault','repair'):
            history = {}
            for row in repository_runs[phase]:
                history.setdefault(row['path'], []).append(row)
            histories[phase] = history
        gaps = repair_gaps(histories['fault'], histories['repair'])
        if gaps:
            return dict(report,reason='Unverified repository-wide repair',repository_workflow_gaps=gaps)
        units=exclusions(folder,entry)
        target_exclusions = exclusions(folder,entry,target_faults=True)
        for unit in target_exclusions:
            for side in ('fault','repair'):
                blob=subprocess.check_output(['git','-C',str(source),'rev-parse',
                                              entry[side]+':'+unit['workflow']],text=True).strip()
                if blob!=unit[side+'_blob']:
                    return dict(report,reason='Stale scope evidence for '+unit['workflow'])
        required=set();unknown=set();skipped={};review_jobs={}
        for phase,configs in [('fault',fault),('repair',repair)]:
            seen,unresolved,excluded=scope_for_tree(configs,repository_runs[phase],ground.get('event','pull_request'))
            apply_scope_review(folder,phase,entry[phase],unresolved,seen,excluded,review_jobs,configs,repository_runs[phase])
            if phase == 'repair':
                historical_green = {p for p, runs in histories[phase].items()
                                    if all(r.get('conclusion') == 'success' for r in runs)}
                missing = ((seen | unresolved) & configs.keys()) - historical_green
                if missing:
                    return dict(report,reason='Missing historical repair workflow evidence',
                                missing_repair_workflows=sorted(missing))
            required.update(seen);unknown.update(unresolved);skipped[phase]=excluded
        repository_jobs, incomplete = original_jobs(task,ground,required,repository_runs=repository_runs)
        required={p for p in required if not exempt(units,p)}
        unknown={p for p in unknown if not exempt(units,p)}
        needed = {path:repository_jobs[path] for path in required}
        for path,names in review_jobs.items():
            if path in needed:needed[path].update(names)
        for path,names in needed.items():
            needed[path]={job for job in names if not exempt(units,path,job)}
        verified=verified_workflows(folder,entry,repair,needed)
    except (ValueError,KeyError,TypeError,OSError,subprocess.SubprocessError,yaml.YAMLError) as exc:
        return dict(report,reason='Cannot verify full scope: '+str(exc)[:300])
    for path in required:
        if path not in fault or path not in repair or not fault[path]['jobs'].keys()<=repair[path]['jobs'].keys():
            incomplete.add(path)
        for wf in (fault.get(path,{}),repair.get(path,{})):
            # A referenced workflow can expand to further jobs and matrices.
            if path not in review_jobs and any('uses' in job for job in wf.get('jobs',{}).values()):
                incomplete.add(path)
    report.update(required=sorted(required),unresolved_triggers=sorted(unknown),excluded_by_event=skipped,
                  expected_jobs={p:sorted(jobs) for p,jobs in needed.items()},incomplete_job_inventory=sorted(incomplete),missing_local_coverage=sorted(required-verified),
                  verified_workflows=sorted(verified))
    failures=retained_failures(task,target_exclusions)
    report.update(replay_exclusions=units,retained_fault_workflows=sorted(failures))
    enough_failures = ground.get('track')!='single_candidate' and len(failures & required)>=2
    report['collection_track']='cross_workflow'
    if enough_failures and not (report['material_gaps'] or unknown or incomplete or required-verified):
        report['status']='verified'
    return report
