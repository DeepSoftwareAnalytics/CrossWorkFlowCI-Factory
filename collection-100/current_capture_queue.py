"""Feed original run evidence to offline workers without waiting for the hourly inspection."""
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import fcntl
import subprocess
import time
import traceback

from current_network import use_cli_account
from collect import load, save
from current_hourly import capture_index, capture_one
from current_php_calibration import CACHE
from current_replay_queue import OUT, QUEUE, candidates, history_path

STATE = QUEUE/'captures'
COOLDOWN = 21600


PARALLEL_CAPTURES = 8


def choose(active=()):
    now = time.time()
    errors = []
    inventory = capture_index(errors)
    accepted = {(r['fault'],r['success']) for r in load(OUT/'accepted.json')}
    costs = {(r['fault'],r['success']):r for r in load(OUT/'cached-replay-cost.json')}
    locked = set(load(CACHE/'status.json')['both_locks_materialized']) if (CACHE/'status.json').exists() else set()
    last = load(OUT/'hourly/capture-attempts.json') if (OUT/'hourly/capture-attempts.json').exists() else {}
    options = []
    counts = Counter()
    for row in candidates():
        task = row['id']
        try:
            pair = row['fault'],row['success']
            prepared = QUEUE/'prepare'/task/'status.json'
            if pair in accepted or task in active:
                continue
            if prepared.exists() and load(prepared)['status'] in ('requires_new_paths','runner_tree_patch_conflict','checkout_lineage_review'):
                continue
            history = load(history_path(row))
            key = 'hourly-'+task
            scope = set(history['success_scope'])
            binding = frozenset((side,sha,path) for side,sha in zip(('fault','repair'),pair) for path in scope
                                if side!='repair' or path not in history.get('pending_local_controls',[]))
            captured = inventory.get(binding)
            if (captured and (not captured.name.startswith('hourly-') or (captured/'actions/hourly-complete.json').exists())
                    and not ((captured/'actions/manifest-gaps.json').exists() and load(captured/'actions/manifest-gaps.json'))):
                counts['already_archived']+=1
                continue
            receipt = STATE/task/'status.json'
            prior = load(receipt) if receipt.exists() else {}
            if max(prior.get('retry_at',0), last.get(key,0)+COOLDOWN)>now:
                counts['cooldown']+=1
                continue
            cost = costs.get(pair,{})
            priority = (task not in locked, len(scope), bool(cost.get('missing_workflows',True)),
                        cost.get('known_jobs',1000),cost.get('max_seconds',100000),-row['priority'],task)
            options.append((priority,row))
        except (KeyError,ValueError,OSError,TypeError) as exc:
            errors.append(dict(task=task,reason=repr(exc)))
    options.sort(key=lambda e:e[0])
    return [row for _,row in options],dict(counts),errors


def recover_interrupted():
    # The single coordinator owns worker.lock before reconciling its predecessor.
    for path in STATE.glob('*/status.json'):
        receipt=load(path)
        if receipt.get('status')!='running':
            continue
        task=path.parent.name
        marker=OUT/'image-inputs'/('hourly-'+task)/'actions/hourly-complete.json'
        complete=(marker.is_file() and marker.stat().st_mtime>=receipt.get('started',0)
                  and load(marker).get('task')==task)
        receipt.update(status='archived' if complete else 'interrupted',finished=time.time(),retry_at=0)
        save(path,receipt)


def main():
    STATE.mkdir(parents=True,exist_ok=True)
    with (STATE/'worker.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        use_cli_account('cwci-captures')
        recover_interrupted()
        active={}
        with ThreadPoolExecutor(PARALLEL_CAPTURES) as workers:
            while True:
                try:
                    for task,(future,started) in list(active.items()):
                        if not future.done():
                            continue
                        retry_at=time.time()+COOLDOWN
                        try:
                            future.result()
                            status,reason='archived',None
                        except subprocess.TimeoutExpired as exc:
                            status,reason='capture_timeout',str(exc)
                            retry_at=time.time()+600
                        except Exception as exc:
                            status,reason='held',repr(exc)
                        save(STATE/task/'status.json',dict(status=status,reason=reason,started=started,
                             finished=time.time(),retry_at=retry_at))
                        del active[task]
                    reached=len(load(OUT/'accepted.json'))>=100
                    if reached and not active:
                        break
                    rows,counts,errors=choose(active)
                    backoff=load(OUT/'github-budget.json').get('resume_at',0)
                    if not reached and backoff<=time.time():
                        for row in rows[:PARALLEL_CAPTURES-len(active)]:
                            task=row['id']
                            started=time.time()
                            save(STATE/task/'status.json',dict(status='running',started=started,retry_at=started+300))
                            active[task]=(workers.submit(capture_one,row,'hourly-'+task),started)
                    names=list(active)
                    save(STATE/'latest.json',dict(updated=time.time(),ready=sum(r['id'] not in active for r in rows),
                         counts=counts,errors=errors,backoff_until=backoff,active=next(iter(names),None),
                         active_tasks=names,worker_limit=PARALLEL_CAPTURES))
                    if active:
                        wait([f for f,_ in active.values()],timeout=10,return_when=FIRST_COMPLETED)
                    else:
                        time.sleep(30)
                except Exception:
                    traceback.print_exc()
                    time.sleep(30)


if __name__=='__main__':
    main()
