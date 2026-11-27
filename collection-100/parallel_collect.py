"""Stream repositories and PRs through independent worker pools, with resumable local checkpoints."""
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

from collect import ROOT, load, save
from developer_batch import BATCH, TARGET, run_batch
from fast_archive import FAST, prepare_archive, publish
from collections import Counter
import replay_preflight
import targeted_faults
import commit_pairs
from mine_recent import recent
from replay_dispatch import Queue
import github_read

OUT = FAST/'streaming'
OLD = FAST/'rolling-1125'
CAPACITY = {'discover': 12, 'screen': 16, 'probe_remote': 1, 'preflight': 8, 'archive': 8, 'prepare': 8, 'replay': 8, 'review': 12}
LANGUAGES = ['Ruby','PHP','Go','TypeScript','JavaScript','Rust','Java','Python','C++','Kotlin','Swift','C#']
EXCLUDED = re.compile(r'exploit|pentest|malware|offensive|red.team|vulnerab', re.I)


def discover(repo):
    if isinstance(repo,dict):return targeted_faults.focused(repo)
    return commit_pairs.discover(*repo) if isinstance(repo,list) else commit_pairs.discover(repo)


def screen(row):
    status, detail = commit_pairs.screen(row)
    return {'pr': row.get('pr'), 'status': status, 'detail': detail}


def repo_page(page, language):
    cutoff = (datetime.now(timezone.utc) - timedelta(days=90)).date().isoformat()
    query = urlencode(dict(q=f'stars:>100 archived:false fork:false pushed:>={cutoff} language:{language}',
                           sort='updated', order='desc', per_page=100, page=page))
    result=github_read.json_response('search/repositories?'+query)
    result.check_returncode()
    return [item['full_name'] for item in json.loads(result.stdout)['items']]


def main():
    OUT.mkdir(exist_ok=True)
    lock = (FAST/'archive-dispatch.lock').open('a')
    fcntl.flock(lock, fcntl.LOCK_EX)
    db = sqlite3.connect(OUT/'queue.sqlite')
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, stage TEXT, payload TEXT, due REAL DEFAULT 0, tries INTEGER DEFAULT 0, note TEXT DEFAULT "")')
    db.execute('CREATE INDEX IF NOT EXISTS stage_due ON jobs(stage,due)')
    def enqueue(key, stage, payload):
        db.execute('INSERT OR IGNORE INTO jobs(id,stage,payload) VALUES(?,?,?)',(key,stage,json.dumps(payload)))
    def move(key, stage, payload, note='', delay=0):
        db.execute('UPDATE jobs SET stage=?,payload=?,note=?,due=?,tries=0 WHERE id=?',
                   (stage,json.dumps(payload),note,time.time()+delay,key))
    def retry(key,stage,reason):
        attempts = db.execute('SELECT tries FROM jobs WHERE id=?',(key,)).fetchone()[0]+1
        delay = min(3600,60*2**min(attempts,6))
        db.execute('UPDATE jobs SET stage=?,tries=?,due=?,note=? WHERE id=?',
                   (stage,attempts,time.time()+delay,reason[:350],key))
    def repository(slug):
        if not EXCLUDED.search(slug):enqueue('runs:'+slug.casefold(),'discover',slug)
    def add_windows():
        # Sample data from runner-supported repositories throughout the full 90-day
        # period. A single most-recent run page can contain only a few hours of CI.
        today=datetime.now(timezone.utc).date()
        for repo in {r['repo'] for r in replay_preflight.registry().values()}:
            if EXCLUDED.search(repo): continue
            monday=today-timedelta(days=today.weekday())
            for offset in range(0,98,7):
                week=monday-timedelta(days=offset)
                end=min(today,week+timedelta(days=6))
                start=max(today-timedelta(days=89),week)
                if start>end: continue
                window=f'{start}..{end}'
                enqueue(f'window:{repo.casefold()}:{window}','targeted',[repo,window])
    if not db.execute("SELECT 1 FROM jobs WHERE stage='targeted' LIMIT 1").fetchone():
        add_windows()
    supported_repos={r['repo'].casefold() for r in replay_preflight.registry().values()}
    results = load(FAST/'archive-results.json')
    accepted_cases=load(FAST/'developer-patch-accepted.json')
    def seed_focus():
        for seed in targeted_faults.seeds(load(FAST/'developer-patch-accepted.json')):
            if not EXCLUDED.search(seed['repo']): enqueue(targeted_faults.key(seed),'targeted',seed)
    seed_focus()
    known_pairs={commit_pairs.identity(r['repo'],r['fault'],r['repair']) for r in accepted_cases}
    def candidate(row,stage):
        key=commit_pairs.identity(row['repo'],row['parent'],row['child'])
        if key in known_pairs or EXCLUDED.search(row['repo']):return
        enqueue(key,stage,row)
        if row.get('source')=='focused_branch':
            db.execute("UPDATE jobs SET payload=json_set(payload,'$.source','focused_branch') WHERE id=? AND stage IN ('screen','probe_remote')",(key,))
    for row in commit_pairs.local_leads(): candidate(row,'screen')
    # Re-screen historical leads using only their endpoints and a source run. Keep
    # old URL-keyed rows for provenance, but stop dispatching the PR-only stages.
    if db.execute('PRAGMA user_version').fetchone()[0]==0:
        for key,stage,raw in db.execute("SELECT id,stage,payload FROM jobs WHERE id LIKE 'https://%' OR json_extract(payload,'$.type')='commit_pair' OR json_extract(payload,'$.track')='commit_pair' OR json_extract(payload,'$.materialized.track')='commit_pair'").fetchall():
            row=json.loads(raw)
            row=row.get('materialized',row)
            if stage.startswith('paused_single') or row.get('type')=='single_candidate':continue
            old=key.startswith('https://')
            if old and stage in ('screen','archive','prepare'):
                db.execute('UPDATE jobs SET stage=? WHERE id=?',('legacy_pr_'+stage,key))
            fault=row.get('parent') or row.get('fault')
            repair=row.get('later_green') or row.get('child') or row.get('repair')
            before=row.get('before') or row.get('runs',{}).get('fault',[])
            if not fault or not repair or not before or not row.get('repo'):continue
            if old and sum(x.get('verdict',x.get('conclusion','')).lower()=='failure' for x in before)<2:continue
            lead=dict(repo=row['repo'],parent=fault,child=repair,type='commit_pair',pr=row.get('pr'),
                      source_run=before[0].get('id') or before[0].get('run_id'))
            if row.get('head_repository_id') and row.get('head_branch'):
                lead.update(head_repository_id=row['head_repository_id'],head_branch=row['head_branch'])
            if old:candidate(lead,'screen')
            elif key not in known_pairs:move(key,'screen',lead)
        db.execute("UPDATE jobs SET stage='discover',due=0,tries=0 WHERE id LIKE 'runs:%' AND stage='done'")
        db.execute('PRAGMA user_version=1')
    db.execute("UPDATE jobs SET stage='legacy_pr_discovery' WHERE id LIKE 'repo:%' AND stage='discover'")
    for entry in load(FAST/'developer-patch-accepted.json'):repository(entry['repo'])
    for (payload,) in db.execute("SELECT payload FROM jobs WHERE id LIKE 'repo:%'").fetchall():repository(json.loads(payload))
    for slug in load(OLD/'repositories.json'):repository(slug)
    for language in LANGUAGES:
        for page in range(1,11):enqueue(f'index:{page}:{language}','index',[page,language])
    # Keep the original payload, retry time and stage for a possible future resumption.
    db.execute("""UPDATE jobs SET stage='paused_single_' || stage
                  WHERE stage IN ('screen','archive','prepare')
                  AND (json_extract(payload,'$.type')='single_candidate'
                       OR json_extract(payload,'$.materialized.track')='single_candidate')""")
    db.execute("UPDATE jobs SET stage='preflight' WHERE stage='archive' AND json_extract(payload,'$.track')='commit_pair' AND json_extract(payload,'$.replay_preflight') IS NULL")
    db.execute("UPDATE jobs SET stage='preflight',due=0 WHERE stage='preflight_deferred_cost'")
    if db.execute('PRAGMA user_version').fetchone()[0]<2:
        db.execute("UPDATE jobs SET due=0 WHERE stage='screen' AND note='Queued for an uncached GitHub request'")
        db.execute('PRAGMA user_version=2')
    db.execute('CREATE TABLE IF NOT EXISTS yield_events(kind TEXT, id TEXT, PRIMARY KEY(kind,id))')
    if not db.execute("SELECT 1 FROM yield_events WHERE kind='started'").fetchone():
        for key in known_pairs:
            db.execute("INSERT OR IGNORE INTO yield_events VALUES('baseline',?)",(key,))
        db.execute("INSERT INTO yield_events VALUES('started','1')")
    db.commit()
    usage_path=OUT/'api-usage.json'
    old=load(usage_path) if usage_path.exists() else {}
    started=old.get('since',datetime.now(timezone.utc).isoformat())
    def record_usage():
        metrics={k:Counter(v) for k,v in old.get('stages',{}).items()}
        for k,v in github_read.stats().items(): metrics.setdefault(k,Counter()).update(v)
        calls=sum(v['outbound'] for v in metrics.values())
        events=dict(db.execute("SELECT kind,count(*) FROM yield_events WHERE kind!='started' GROUP BY kind"))
        rates={k:round(100*events.get(k,0)/calls,3) if calls else None for k in ('ready','accepted')}
        save(usage_path,dict(since=started,updated_at=datetime.now(timezone.utc).isoformat(),
             measurement_scope="collector subprocess calls through github_read; independently launched preparation is outside this denominator",
             stages=metrics,outbound=calls,unique_outcomes=events,per_100_requests=rates,
             quotas=github_read.quota_status()))
    workers={stage:ThreadPoolExecutor(count,thread_name_prefix=stage) for stage,count in CAPACITY.items() if stage!='review'}
    workers['index']=ThreadPoolExecutor(1,thread_name_prefix='index')
    workers['targeted']=ThreadPoolExecutor(1,thread_name_prefix='targeted')
    os.environ['CI_REVIEW_WORKERS']=str(CAPACITY['review'])
    tasks={};replays={}; queue=Queue(workers['replay']); active={}; dirty=True;last_publish=0
    running=set(); last_status=0; blocked_until={}; frozen=False
    statusfile=OUT/'status.json'
    last_seed_count=len(accepted_cases)
    paused=False
    if statusfile.exists():
        deadline=max(load(statusfile).get('rate_backoff_until',{}).values(),default=0)
        github_read.restore(deadline,old.get('quotas',{}))
        if deadline>time.time():
            blocked_until.update({stage:deadline for stage in ('discover','targeted','index','archive','screen','probe_remote','prepare')})
    functions={'preflight':replay_preflight.assess,'prepare':prepare_archive,'archive':commit_pairs.archive,
               'targeted':discover,'screen':screen,'probe_remote':screen,'discover':discover,'index':lambda pair:repo_page(*pair)}
    last_preflight_reset=0
    discovery_date=datetime.now(timezone.utc).date()
    while True:
        current=time.time()
        if datetime.now(timezone.utc).date()!=discovery_date:
            discovery_date=datetime.now(timezone.utc).date()
            add_windows()
            if discovery_date.weekday()==0: seed_focus()
            for row in commit_pairs.local_leads(): candidate(row,'screen')
            db.commit()
        if current-last_preflight_reset>=86400:
            # Reconsider retained leads when the scope or runner support changes.
            db.execute("UPDATE jobs SET stage='preflight' WHERE stage GLOB 'preflight_*' AND due<=?",(current,))
            db.commit()
            last_preflight_reset=current
        if (dirty and current-last_publish>=5) or current-last_publish>=180:
            try:
                eligible=publish(results)
            except github_read.Backoff:
                time.sleep(2)
                continue
            accepted={r['id'] for r in load(FAST/'developer-patch-accepted.json')}
            if len(accepted)!=last_seed_count:
                seed_focus()
                last_seed_count=len(accepted)
            launched=queue.dispatch(eligible,accepted)
            for name in launched.values():
                if queue.rows[name].get('adapter') not in ('schema','schema_family','reviewed_schema'): continue
                row=load(ROOT/'tasks'/name/'task.json')
                ident=commit_pairs.identity(row['repository']['repo'],row['commits']['fault'],row['commits']['repair'])
                db.execute("INSERT OR IGNORE INTO yield_events VALUES('ready',?)",(ident,))
            for row in load(FAST/'developer-patch-accepted.json'):
                ident=commit_pairs.identity(row['repo'],row['fault'],row['repair'])
                if not db.execute("SELECT 1 FROM yield_events WHERE kind='baseline' AND id=?",(ident,)).fetchone():
                    db.execute("INSERT OR IGNORE INTO yield_events VALUES('ready',?)",(ident,))
                    db.execute("INSERT OR IGNORE INTO yield_events VALUES('accepted',?)",(ident,))
            db.commit()
            replays.update(launched)
            last_publish=current;dirty=False;frozen=len(accepted)>=TARGET
        backlog=db.execute("SELECT count(*) FROM jobs WHERE stage IN ('screen','probe_remote','preflight','archive','prepare') AND due<=?",(current,)).fetchone()[0]
        paused=backlog>32 if paused else backlog>=128
        for stage,fn in functions.items():
            cooling=current < blocked_until.get(stage,0)
            offline=cooling and stage in ('screen','targeted','discover')
            if frozen or (cooling and not offline and stage!='preflight'):continue
            if paused and stage in ('discover','index'):continue
            limit=CAPACITY.get(stage,1)
            free=limit-sum(s==stage for _,s,_ in tasks.values())
            if free<=0:continue
            # Prefetch only one new repository page while there is a backlog of discoverable repositories.
            if stage=='index' and db.execute("SELECT count(*) FROM jobs WHERE stage='discover' AND due<=?",(current,)).fetchone()[0]>64:continue
            order="CASE WHEN id LIKE 'https://%' THEN 1 ELSE 0 END, due,rowid"
            if stage=='probe_remote' and int(current)//30%4:
                order="CASE WHEN json_extract(payload,'$.source')='focused_branch' THEN 0 ELSE 1 END,"+order
            rows=db.execute("SELECT id,payload FROM jobs WHERE stage=? AND due<=? ORDER BY "+order+" LIMIT ?",
                            (stage,current,limit+free)).fetchall()
            for key,raw in rows:
                if key in running:continue
                data=json.loads(raw)
                cache_first=(stage=='screen' and data['repo'].casefold() not in supported_repos)
                job=(workers[stage].submit(github_read.cached_only,fn,data)
                     if offline or cache_first else workers[stage].submit(fn,data))
                running.add(key)
                tasks[job]=(key,stage,data)
                free-=1
                if not free:break
        if current-last_status>=5:
            active={stage:sum(s==stage for _,s,_ in tasks.values()) for stage in functions}
            active['replay']=len(replays)
            counts=dict(db.execute('SELECT stage,count(*) FROM jobs GROUP BY stage'))
            resume=max(blocked_until.values(),default=0)
            quota_state={'waiting':resume>current,'retry_at':datetime.fromtimestamp(resume,timezone.utc).isoformat() if resume>current else None,
                         'seconds_to_retry':max(0,round(resume-current))}
            save(OUT/'status.json',dict(updated_at=datetime.now(timezone.utc).isoformat(),accepted=len(accepted),
                 discovery_source="actions_commit_pairs",pair_scope="all_events",collection_scope="cross_workflow_only",github_request_limit=github_read.MAX_CONCURRENT_REQUESTS,github_request_interval_seconds=github_read.MIN_REQUEST_INTERVAL,limits=CAPACITY,submitted=active,checkpoint_counts=counts,broad_discovery_paused=paused,actionable_backlog=backlog,github_backoff=quota_state,rate_backoff_until=blocked_until))
            record_usage()
            last_status=current
        if frozen and not tasks and not replays:
            if BATCH.exists():run_batch()
            break
        pending=[*tasks,*replays]
        if not pending:
            time.sleep(2);continue
        finished,_=wait(pending,timeout=2,return_when=FIRST_COMPLETED)
        for future in finished:
            if future in replays:
                queue.finish(replays.pop(future),future);dirty=True;continue
            key,stage,data=tasks.pop(future);running.remove(key)
            try:
                value=future.result()
                if stage=='index':
                    for slug in value:repository(slug)
                elif stage in ('discover','targeted'):
                    leads,error=value
                    for row in leads:
                        if row.get('type')=='branch_window':
                            enqueue(targeted_faults.key(row),'targeted',row)
                        else:candidate(row,'screen')
                    if error and not ('Could not resolve to a Repository' in error or 'HTTP 404' in error):
                        raise RuntimeError(error)
                elif stage in ('screen','probe_remote'):
                    if value['status']=='qualified':
                        move(key,'preflight',value['detail']);continue
                    move(key,'screened',data,json.dumps(value,ensure_ascii=False));continue
                elif stage=='preflight':
                    target='archive' if value['status']=='archive' else 'preflight_'+value['status']
                    move(key,target,dict(data,replay_preflight=value),value['status'],delay=0 if target=='archive' else 86400)
                    continue
                elif stage=='archive' and 'materialized' in value:
                    move(key,'prepare',value);continue
                else:
                    results[key]=value;save(FAST/'archive-results.json',results);dirty=True
                move(key,'done',data)
            except Exception as exc:
                reason=str(getattr(exc,'stderr','') or exc) or type(exc).__name__
                if isinstance(exc,github_read.CacheMiss):
                    if stage=='screen' and data['repo'].casefold() not in supported_repos:
                        move(key,'probe_remote',data,reason)
                        continue
                    db.execute('UPDATE jobs SET due=?,note=? WHERE id=?',(max(time.time()+5,blocked_until.get(stage,0)),reason,key))
                    continue
                if isinstance(exc,github_read.Backoff):
                    blocked_until.update({k:github_read.resume_at() for k in functions if k!='preflight'})
                elif 'rate limit' in reason.lower() or '429' in reason:
                    blocked_until[stage]=time.time()+90
                retry(key,stage,reason)
                print(stage,key,'retry',reason[:120],flush=True)
            finally:db.commit()


if __name__=='__main__':main()
