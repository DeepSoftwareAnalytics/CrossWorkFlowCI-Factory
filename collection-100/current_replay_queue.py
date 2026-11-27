"""Continuously prepare actual runner checkouts and dispatch supported frozen offline baselines."""
import fcntl
import gzip
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from collect import ROOT, load, save
from checkout_evidence import project_checkouts

OUT = ROOT / 'current-review'
QUEUE = OUT / 'replay-queue'
TOOLS = OUT / 'image-tools'
SHA = re.compile(r'[0-9a-f]{40}')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def history_path(row):
    return OUT/'history'/(row['repository'].replace('/', '__')+'-'+row['fault']+'-'+row['success']+'.json')


def candidates():
    costs = {(r['fault'], r['success']): r for r in load(OUT/'cached-replay-cost.json')}
    excluded = {(r['fault'], r['success']) for r in load(OUT/'difficulty-decisions.json')
                if r['decision'].startswith(('excluded', 'hold'))}
    rows = {}
    for row in load(OUT/'difficulty-shortlist.json'):
        pair = row['fault'], row['success']
        if pair in excluded or pair in rows or row['stage'] != 'candidate_for_image_preflight':
            continue
        history = history_path(row)
        if not history.exists() or load(history)['decision'] not in (
                'new_archive_for_scope_review', 'existing_archive_for_scope_review'):
            continue
        rows[pair] = row
    def rank(row):
        cost = costs.get((row['fault'],row['success']), {})
        return (not (OUT/'source-preflight'/row['id']/'result.json').exists(),
                not bool(cost), bool(cost.get('missing_workflows')), cost.get('max_seconds',100000),
                -row['priority'])
    return sorted(rows.values(), key=rank)


def prepare(row, folder):
    taskdir = ROOT/'tasks'/row['id']
    task = load(taskdir/'task.json')
    patch = taskdir/'developer-fix.patch'
    repo = row['repository']
    assert re.fullmatch(r'[\w.-]+/[\w.-]+',repo) and all(SHA.fullmatch(row[k]) for k in ('fault','success'))
    assert [task['commits'][k] for k in ('fault','repair')] == [row['fault'],row['success']]
    patch_hash = digest(patch)
    assert patch_hash == task['developer_patch']['sha256']
    by_run = {r['id']: r for r in task['workflow_runs'] if r['phase']=='fault' and r['conclusion']=='failure'}
    targets = {w['workflow'] for w in row['target_workflows']}
    evidence = {}
    extra=folder/'additional-logs.json'
    entries=[*task['execution_logs'],*(load(extra) if extra.exists() else [])]
    seen=set()
    for entry in entries:
        run = by_run.get(entry.get('run_id'))
        if not run or run['workflow'] not in targets or entry.get('phase')!='fault':
            continue
        path = (folder if entry.get('source')=='scheduled_failed_job' else taskdir)/entry.get('file','')
        if not path.is_file() or path.suffix!='.gz': continue
        jobs = {j['id'] for j in run['jobs'] if j['conclusion']=='failure' and
                any(s['conclusion']=='failure' for s in j.get('steps',[]))}
        if entry.get('job_id') not in jobs: continue
        with gzip.open(path,'rt',errors='replace') as stream:
            commits = project_checkouts(stream.read(), repo)
        if not commits or (entry['job_id'],tuple(commits)) in seen:continue
        seen.add((entry['job_id'],tuple(commits)))
        evidence.setdefault(run['workflow'],[]).append(dict(run=run['id'],job=entry['job_id'],commits=commits,
                                                           file=str(path.relative_to(ROOT)),sha256=digest(path)))
    result = dict(checkout_parser_version=2,fault=row['fault'],success=row['success'],repository=repo,patch_sha256=patch_hash,
                  target_checkout_logs=evidence,missing_targets=sorted(targets-evidence.keys()))
    checkouts = [entry['commits'] for entries in evidence.values() for entry in entries]
    if result['missing_targets'] or not checkouts or any(len(c)!=1 or c!=checkouts[0] for c in checkouts):
        return dict(result,status='needs_target_checkout_evidence')
    checkout = result['checkout'] = checkouts[0][0]
    gitdir = OUT/'source-preflight'/row['id']/'git'
    gitdir.mkdir(parents=True,exist_ok=True)
    env = dict(os.environ,GIT_TERMINAL_PROMPT='0',GIT_ALLOW_PROTOCOL='https:http:file',GIT_NO_LAZY_FETCH='1')
    def git(*args, must=True):
        return subprocess.run(['git','-c','core.hooksPath=/dev/null','-C',gitdir,*args],
                              env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=120,check=must)
    git('init','--bare','--quiet')
    cached = ROOT.parent/'harder-prs/sources'/repo.replace('/','__')
    if cached.exists() and not (gitdir/'objects/info/alternates').exists():
        alt=subprocess.run(['git','-C',cached,'rev-parse','--path-format=absolute','--git-path','objects'],
                           capture_output=True,text=True,check=True).stdout.strip()
        if Path(alt).is_dir(): (gitdir/'objects/info/alternates').write_text(alt+'\n')
    if git('cat-file','-e',checkout+'^{tree}',must=False).returncode:
        if load(OUT/'github-budget.json').get('resume_at',0)>time.time():
            return dict(result,status='await_remote_backoff')
        ret=git('fetch','--no-tags','--no-write-fetch-head','--depth=1','https://github.com/'+repo+'.git',checkout,must=False)
        if ret.returncode:
            return dict(result,status='checkout_fetch_pending',git_exit=ret.returncode,
                        diagnostic=ret.stderr.decode(errors='replace')[-250:])
    # Check that the logged checkout actually contains the fault head or its exact tree.
    commit=git('cat-file','-p',checkout).stdout.decode(errors='replace').split('\n\n',1)[0]
    parents=re.findall('^parent ([0-9a-f]{40})$',commit,re.M)
    if row['fault']!=checkout and row['fault'] not in parents:
        return dict(result,status='checkout_lineage_review',parents=parents)
    with tempfile.TemporaryDirectory() as tmp:
        env['GIT_INDEX_FILE']=tmp+'/index'
        git('read-tree',checkout)
        ret=git('apply','--cached','--binary',patch,must=False)
        if ret.returncode:return dict(result,status='runner_tree_patch_conflict')
        new=git('diff','--cached','--no-renames','--name-only','--diff-filter=A','-z',checkout).stdout
        if new:return dict(result,status='requires_new_paths',added=os.fsdecode(new).strip('\0').split('\0'))
        result.update(fault_tree=git('rev-parse',checkout+'^{tree}').stdout.decode().strip(),
                      patched_tree=git('write-tree').stdout.decode().strip())
    return dict(result,status='runner_tree_prepared')


def java_package(p, eligible):
    m=load(p); pair=m.get('fault'),m.get('success')
    if pair not in eligible or not (p.parent/'upstream/runs.json').is_file(): return None
    wanted={'.github/workflows/java-21.yml','.github/workflows/java-25.yml'}
    if {w['workflow'] for w in eligible[pair]['target_workflows']}!=wanted: return None
    if set(load(history_path(eligible[pair]))['success_scope'])!=wanted: return None
    if not all((p.parent/f).is_file() for f in ('developer.patch','image.tar','fault.pack')): return None
    patch=digest(p.parent/'developer.patch')
    if patch!=m.get('patches',{}).get('developer') or patch!=digest(ROOT/'tasks'/eligible[pair]['id']/'developer-fix.patch'):return None
    key=hashlib.sha256((digest(p)+patch+digest(TOOLS/'replay_jnosql.py')+
                        digest(p.parent/'upstream/runs.json')).encode()).hexdigest()
    return key,(p.parent,'java')


def php_package(review, eligible):
    bundle=review.parents[1]
    manifest=bundle/'manifest.json'
    m=load(manifest)
    if not m.get('cells'):return None
    info=load(review)
    row=eligible.get((info['fault'],info['success']))
    if not row or digest(manifest)!=info.get('manifest_sha256'):return None
    patch=review.parent/'developer-fix.patch'
    applicability=load(review.parent/'developer-applicability.json')
    if not patch.is_file() or not (bundle/'image.tar').is_file() or not (bundle/'fault.pack').is_file():return None
    patch_sha=digest(patch)
    if applicability['status']!='applicable' or applicability['fault']!=row['fault'] or applicability['patch_sha256']!=patch_sha:return None
    if patch_sha!=digest(ROOT/'tasks'/row['id']/'developer-fix.patch'):return None
    scope={c['workflow'] for c in m['cells']}
    if scope!=set(load(history_path(row))['success_scope']):return None
    if {c['workflow'] for c in m['cells'] if c['fault_rc']}!={w['workflow'] for w in row['target_workflows']}:return None
    key=hashlib.sha256((digest(manifest)+patch_sha+digest(TOOLS/'replay_doctrine.py')+
                        digest(review.parent/'full-ci-scope.json')).encode()).hexdigest()
    return key,(bundle,'php')




def packages(rows, errors=None):
    eligible={(r['fault'],r['success']):r for r in rows}
    root=OUT/'image-bundles'
    scheduled=set()
    for pattern,resolve in [('*/manifest.json',java_package),('*/evidence/review.json',php_package)]:
        for path in sorted(root.glob(pattern)):
            try:
                result=resolve(path,eligible)
            except (ValueError,OSError,KeyError,TypeError,AttributeError) as exc:
                if errors is not None:
                    errors.append(dict(file=str(path),reason=repr(exc)))
                continue
            if result is not None:
                manifest=load(result[1][0]/'manifest.json')
                if not manifest.get('success'):manifest=load(result[1][0]/'evidence/review.json')
                scheduled.add((manifest.get('fault'),manifest.get('success')))
                yield result
    from bundle_factory import dispatchable
    for result in dispatchable([r for r in rows if (r['fault'],r['success']) not in scheduled],errors):
        yield result


def first_round_metrics(errors=None):
    # Retiring a reviewed candidate must not erase its completed work from throughput.
    pairs = {}
    from itertools import chain
    for manifest in chain((OUT/'image-bundles').glob('*/manifest.json'),(OUT/'generated-bundles').glob('*/*/manifest.json')):
        try:
            metadata = load(manifest)
            if not metadata.get('success'):
                review = manifest.parent/'evidence/review.json'
                if not review.is_file():
                    continue
                metadata = load(review)
            if metadata.get('fault') and metadata.get('success'):
                pairs[digest(manifest)] = metadata['fault'], metadata['success']
        except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
            if errors is not None:
                errors.append(dict(file=str(manifest),reason=repr(exc)))
    completed, matched = set(), set()
    since = time.time()-3600
    for receipt in (QUEUE/'replay').glob('*/round-1.json'):
        try:
            if receipt.stat().st_mtime < since:
                continue
            data = load(receipt)
            pair = pairs.get(data.get('manifest_sha256'))
            sides = data.get('sides', [])
            if not pair or len(sides) != 2 or not all(side.get('rows') for side in sides):
                continue
            completed.add(pair)
            if data['matched']:
                matched.add(pair)
        except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
            if errors is not None:
                errors.append(dict(file=str(receipt),reason=repr(exc)))
    return dict(completed_pairs=len(completed), matched_pairs=len(matched))


def replay(spec,dest):
    bundle,family=spec
    with (dest/'execution.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        return replay_rounds(bundle,family,dest)


def replay_rounds(bundle,family,dest):
    for trial in (1,2,3):
        finished=dest/f'round-{trial}.json'
        if finished.exists():
            summary=load(finished)
        else:
            attempt=Path(tempfile.mkdtemp(prefix=f'round-{trial}-',dir=dest))
            cmd=[sys.executable,TOOLS/'replay_jnosql.py','--package',bundle,'--output',attempt,
                 '--developer-baseline','--round',str(trial),'--workers','4']
            if family=='generated':
                cmd=[sys.executable,ROOT/'bundle_runtime.py',bundle,attempt,'--round',str(trial)]
            if family=='php':
                cmd=[sys.executable,TOOLS/'replay_doctrine.py',bundle,attempt,
                     '--developer-baseline','--round',str(trial),'--workers','8']
            with (attempt/'driver.log').open('wb') as log:
                run=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT)
            if not (attempt/'baseline.json').is_file():
                return dict(status='runner_setup_pending',exit=run.returncode,attempt=str(attempt))
            summary=load(attempt/'baseline.json')
            summary['attempt']=str(attempt)
            save(finished,summary)
        if any(s['seconds']>1200 for s in summary['sides']):
            return dict(status='over_budget_needs_independent_confirmation',round=trial)
        if not summary['matched']:return dict(status='baseline_mismatch_review',round=trial)
    return dict(status='developer_baseline_three_rounds',rounds=3)


def delay(status,attempt):
    if status in ('checkout_fetch_pending','await_remote_backoff','runner_setup_pending','worker_error'):
        return min(21600,300*2**min(attempt-1,6))
    return None


def main():
    QUEUE.mkdir(exist_ok=True)
    with (QUEUE/'worker.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        active={}; last_refresh=0; rows=[]
        with ThreadPoolExecutor(4) as prep, ThreadPoolExecutor(2) as runners:
            while len(load(OUT/'accepted.json'))<100:
                now=time.time()
                for key,(future,dest,attempt,stage) in list(active.items()):
                    if not future.done():continue
                    try: report=future.result()
                    except Exception as exc:report=dict(status='worker_error',reason=str(exc)[:250])
                    wait=delay(report['status'],attempt)
                    report.update(finished_at=now,attempts=attempt,retry_at=now+wait if wait else None)
                    save(dest/'status.json',report);del active[key]
                    print(stage,key,report['status'],flush=True)
                if now-last_refresh>=60:
                    rows=candidates();last_refresh=now
                mem=int(next(l for l in Path('/proc/meminfo').read_text().splitlines() if l.startswith('MemAvailable:')).split()[1])//1024**2
                pressure=os.getloadavg()[0]/max(1,len(os.sched_getaffinity(0)))
                limit=1 if mem<16 or pressure>0.9 else 2 if pressure>0.65 or mem<32 else 4
                def submit(key,stage,worker,args):
                    dest=QUEUE/stage/key; dest.mkdir(parents=True,exist_ok=True)
                    prior=load(dest/'status.json') if (dest/'status.json').exists() else {}
                    if prior and (not prior['retry_at'] or prior['retry_at']>now):return
                    if key in active:return
                    pool=prep if stage=='prepare' else runners
                    active[key]=(pool.submit(worker,*args,dest),dest,prior.get('attempts',0)+1,stage)
                for row in rows:
                    if sum(v[3]=='prepare' for v in active.values())>=limit:break
                    submit(row['id'],'prepare',prepare,(row,))
                bundle_errors=[]
                available=list(packages(rows,bundle_errors))
                for key,bundle in available:
                    if mem<16 or sum(v[3]=='replay' for v in active.values()) >= (2 if mem>=64 and pressure<0.65 else 1):break
                    submit(key,'replay',replay,(bundle,))
                counts=Counter(load(p)['status'] for p in QUEUE.glob('*/*/status.json'))
                save(QUEUE/'status.json',dict(updated=time.time(),prepare_limit=limit,available_gib=mem,
                     load_per_cpu=round(pressure,3),shortlisted=len(rows),supported_bundles=len(available),first_round_last_hour=first_round_metrics(bundle_errors),bundle_errors=bundle_errors,
                     active={key:v[3] for key,v in active.items()},outcomes=counts))
                time.sleep(5)

if __name__=='__main__':
    main()
