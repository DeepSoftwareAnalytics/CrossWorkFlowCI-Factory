"""Accept in-scope PRs on full developer-patch replay and freeze a batch before minimization."""
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import os
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from collect import ROOT, load, save
from replay_scope import exclusions, excluded as exempt, uncovered_history

TARGET=100
OUT=ROOT/'recent-90d/quick-search'
BENCH=ROOT.parent/'benchmark'
BATCH=OUT/'minimum-patch-batch.json'

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def score_passed(score, workflows, expected_jobs):
    if 'workflows' in score:
        states=score['workflows']
        return (isinstance(states,dict) and workflows<=states.keys() and
                score.get('verdict')=='passed' and all(v=='passed' for v in states.values()))
    jobs=score.get('jobs',{})
    return (isinstance(jobs,dict) and set(jobs)==expected_jobs and all(v is True for v in jobs.values())
            and (score.get('passed') is True or score.get('all_workflows_passed') is True))

def candidate_replay(folder):
    from replay_timing import timeout_exclusion
    if (folder/'task.json').is_file() and timeout_exclusion(folder,load(folder/'task.json')['commits']):
        return None
    name=folder.name
    bench_scores=BENCH/'reference-scores'/name
    paths=sorted((folder/'scores').glob('**/score.json'))
    receipt=folder/'developer-replay.json'
    stability=folder/'stability.json'
    if not (paths or receipt.is_file() or stability.is_file() or (bench_scores/'results.json').is_file()):
        return None
    task=load(folder/'task.json')
    ground=load(folder/'ground-truth.json')
    if ground.get('track')=='single_candidate':
        return None
    from replay_inventory import linux_scope
    if linux_scope(task,ground)[0]!='linux':
        return None
    units=exclusions(folder,ground)
    workflows={w for w in task['workflows']['repair'] if not exempt(units,w)}
    fault,repair=(task['commits'][k] for k in ('fault','repair'))
    if ((ground['fault'],ground['repair'])!=(fault,repair) or not ground['verified_passing_reference_for_selected_workflows']
            or len(ground['failing_workflows_with_job_evidence'])<2 or len(workflows)<2):
        return None
    if not ground['all_runs_inventoried'] or uncovered_history(ground,units):
        return None
    patch=folder/'developer-fix.patch'
    if not patch.is_file():return None
    sha=digest(patch)
    if sha!=task['developer_patch'].get('sha256'):return None
    applicability=folder/'developer-applicability.json'
    if applicability.is_file():
        check=load(applicability)
        if (check.get('fault'),check.get('patch_sha256'))==(fault,sha) and check.get('status')=='inapplicable':
            return None
    required={Path(w).stem for w in workflows}

    evidence=None
    if receipt.is_file():
        # Produced by an actual replay on the failing checkout. The per-workflow logs are immutable inputs.
        rec=load(receipt)
        if (rec.get('fault'),rec.get('repair'),rec.get('patch_sha256'))==(fault,repair,sha):
            runs=rec.get('workflows',{})
            if isinstance(runs,dict) and workflows<=runs.keys() and all(
                isinstance(run,dict) and run.get('outcome')=='success' and isinstance(run.get('log'),str)
                and (folder/run['log']).is_file()
                and digest(folder/run['log'])==run.get('log_sha256') for run in (runs[w] for w in workflows)):
                evidence=receipt
    if evidence is None and (bench_scores/'results.json').is_file():
        problem=load(BENCH/'tasks'/name/'problem.json')
        meta=load(BENCH/'tasks'/name/'evidence.json')
        trials=load(bench_scores/'results.json')
        if ((problem['fault_commit'],meta['fix'])==(fault,repair) and digest(bench_scores/'submitted.patch')==sha
            and required=={r['workflow'] for r in trials} and all(r['task']==name and r['revision']=='bad'
            and r['outcome']=='success' and r['matched'] for r in trials)):
            evidence=bench_scores/'results.json'
    stable=load(stability) if stability.is_file() else {}
    expected_jobs=set(stable.get('job_repeats',{})) or required
    for scorefile in paths:
        if evidence is not None:break
        rec=load(scorefile)
        bound=rec.get('fault',fault)==fault and rec.get('expected_repair_head',repair)==repair
        if bound and rec.get('patch_sha256')==sha and score_passed(rec,workflows,expected_jobs):
            # Older score formats do not embed commit IDs: require their pinned task-level record.
            records=[stability,folder/'admission.json',folder/'local-calibration/evidence.json']
            for proof in records:
                if not proof.is_file():continue
                p=load(proof)
                if ((p.get('fault'),p.get('repair'))==(fault,repair)
                    and p.get('patch_sha256',p.get('developer_patch_sha256'))==sha
                    and set(p.get('workflow_files',[]))==workflows):
                    evidence=scorefile
                    break
    if evidence is None and stable.get('checkouts') and stable.get('status')=='verified':
        # Some matrix runners persist one patched receipt per job, including allowed failures.
        if ((stable['fault'],stable['repair'],stable['patch_sha256'])==(fault,repair,sha)
                and set(stable['workflow_files'])==workflows and stable.get('job_repeats')):
            eq=load(folder/'patch-equivalence.json')
            tree=stable['checkouts']['repair']['tree']
            equivalent=eq['equals_tested_repair_tree'] and any(
                x['file']['sha256']==sha and x['resulting_tree']==tree for x in eq['patches'])
            passed=equivalent
            for job in stable['job_repeats'].values():
                trials=job['trials'].get('patched',[])
                passed=passed and bool(trials)
                for trial in trials:
                    result=folder/trial['result']['file']
                    log=folder/trial['log']['file']
                    if not result.is_file() or not log.is_file() or digest(result)!=trial['result']['sha256'] or digest(log)!=trial['log']['sha256']:
                        passed=False;break
                    r=load(result)
                    passed=passed and r.get('state')=='patched' and r.get('checkout')==stable['checkouts']['fault']['commit'] and (
                        r.get('exit')==0 or (job.get('optional') and r.get('exact_repair_outcome') is True))
            if passed:evidence=stability
    if evidence is None:return None
    return dict(id=name,pr=task['repository']['pr'],repo=task['repository']['repo'],language=task['repository']['language'],
                fault=fault,repair=repair,patch_sha256=sha,workflows=sorted(workflows),
                evidence=str(evidence.relative_to(ROOT.parent)),evidence_sha256=digest(evidence))

def replay_evidence(folder, *, audit=None):
    from gt_acceptance import review
    entry=candidate_replay(folder)
    if entry is None:
        return None
    result=review(folder,entry)
    if audit is not None:
        audit[folder.name]=result
    if result['status']!='verified':
        return None
    entry['workflows']=result['verified_workflows']
    return entry

def publish_batch(ids):
    accepted={}
    audit={}
    def review_one(name):
        details = {}
        entry = replay_evidence(ROOT/'tasks'/name, audit=details)
        return entry, details

    workers = max(1, min(16, int(os.environ.get('CI_REVIEW_WORKERS', 4))))
    with ThreadPoolExecutor(workers) as pool:
        for entry, details in pool.map(review_one, sorted(ids)):
            audit.update(details)
            if entry:
                accepted.setdefault((entry['repo'].casefold(),entry['fault'],entry['repair']),entry)
    save(OUT/'full-gt-review.json',audit)
    cases=list(accepted.values())
    save(OUT/'developer-patch-accepted.json',cases)
    with NamedTemporaryFile('w',dir=OUT.parent,delete=False,newline='') as tmp:
        writer=csv.DictWriter(tmp,fieldnames=['id','pr','repo','language','fault','repair','patch_sha256','workflows','evidence','evidence_sha256'])
        writer.writeheader()
        for case in cases:
            writer.writerow(dict(case,workflows=';'.join(case['workflows'])))
    Path(tmp.name).replace(OUT.parent/'accepted.csv')
    if len(cases)>=TARGET and not BATCH.exists():
        # Open exclusively via hard link so another publisher cannot replace the first cohort.
        with NamedTemporaryFile('w',dir=OUT,delete=False) as tmp:
            json.dump(cases[:TARGET],tmp,indent=1)
        try:os.link(tmp.name,BATCH)
        except FileExistsError:pass
        finally:Path(tmp.name).unlink()
    return len(cases)

def batch_for_minimum(name=None):
    if not BATCH.exists():
        path=OUT/'developer-patch-accepted.json'
        n=len(load(path)) if path.exists() else 0
        raise ValueError(f'Developer patches accepted: {n}/{TARGET}. Minimization deferred.')
    cohort=load(BATCH)
    if len(cohort)!=TARGET or len({(r['repo'].casefold(),r['fault'],r['repair']) for r in cohort})!=TARGET:
        raise ValueError('Invalid frozen cohort')
    if name is not None and not any(r['id']==name and digest(ROOT/'tasks'/name/'developer-fix.patch')==r['patch_sha256'] for r in cohort):
        raise ValueError('Task or developer patch not in frozen cohort')
    return cohort

def run_batch():
    if not BATCH.exists():return
    import fcntl
    with (OUT/'minimum-batch.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return
        refine_cohort(batch_for_minimum())

def refine_cohort(cohort):
    from minimum_patch import minimum
    statuses={}
    for entry in cohort:
        name=entry['id']
        work=ROOT/'tasks'/name/'minimum'
        proof=work/'proof.json'
        if proof.is_file() and load(proof).get('developer_sha256')==entry['patch_sha256']:
            statuses[name]='verified';continue
        try:
            minimum(name,6,4)
            statuses[name]=load(work/'progress.json')['status']
        except (ValueError,RuntimeError,FileNotFoundError) as exc:
            statuses[name]='deferred: '+str(exc)
        save(OUT/'minimum-batch-status.json',statuses)
    save(OUT/'minimum-batch-status.json',statuses)
