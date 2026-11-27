"""Recover missing failed-workflow checkout evidence without downloading a run-wide ZIP."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
import fcntl
import gzip
import os
import subprocess
import tempfile
import time

from collect import github_read, load, save, ROOT
from current_network import session, use_cli_account
from checkout_evidence import project_checkouts
from current_replay_queue import OUT, QUEUE, candidates, prepare


def recover(row,folder):
    status=load(folder/'status.json')
    if status.get('checkout_parser_version') != 2:
        updated = prepare(row,folder)
        updated.update(finished_at=time.time(), attempts=status.get('attempts',0)+1, retry_at=None)
        if updated['status'] in ('checkout_fetch_pending','await_remote_backoff'):
            updated['retry_at']=time.time()+600
        save(folder/'status.json',updated)
        status=updated
        if status['status']!='needs_target_checkout_evidence':
            return status['status']
    task=load(ROOT/'tasks'/row['id']/'task.json')
    attempts_file=folder/'log-retries.json'
    attempts=load(attempts_file) if attempts_file.exists() else {}
    extra=folder/'additional-logs.json'
    entries=load(extra) if extra.exists() else []
    known={e['job_id'] for e in entries}
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        for run in task['workflow_runs']:
            if run['phase']!='fault' or run['workflow'] not in status.get('missing_targets',[]) or run['conclusion']!='failure':continue
            for job in run.get('jobs',[]):
                if job['conclusion']!='failure' or not any(s['conclusion']=='failure' for s in job.get('steps',[])):continue
                jid=job['id'];previous=attempts.get(str(jid),{})
                if jid in known or previous.get('retry_at',0)>time.time():continue
                raw=Path(tmp)/'job.txt';dest=folder/f'job-{jid}.txt.gz'
                with session(),raw.open('wb') as stream:
                    response=github_read.run(['gh','api',f"repos/{row['repository']}/actions/jobs/{jid}/logs"],
                                             stdout=stream,stderr=subprocess.PIPE,timeout=70)
                reason='download_failed'
                if response.returncode==0:
                    data=raw.read_bytes()
                    if project_checkouts(data.decode(errors='replace'),row['repository']):
                        with gzip.open(dest,'wb') as stream:stream.write(data)
                        entries.append(dict(source='scheduled_failed_job',phase='fault',run_id=run['id'],job_id=jid,file=dest.name))
                        save(extra,entries)
                        updated=prepare(row,folder)
                        updated.update(finished_at=time.time(),attempts=status.get('attempts',0)+1,retry_at=None)
                        if updated['status'] in ('checkout_fetch_pending','await_remote_backoff'):updated['retry_at']=time.time()+600
                        save(folder/'status.json',updated)
                        return updated['status']
                    reason='no_checkout_in_job_log'
                elif b'404' in response.stderr or b'410' in response.stderr:reason='unavailable_job_log'
                count=previous.get('attempts',0)+1
                attempts[str(jid)]=dict(reason=reason,attempts=count,retry_at=time.time()+(86400 if reason!='download_failed' else min(21600,600*2**min(5,count-1))))
                save(attempts_file,attempts)
                return reason
    return 'waiting_for_new_evidence'


def main():
    with (QUEUE/'log-worker.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        use_cli_account('cwci-checkout-logs')
        revisit={}
        active={}
        with ThreadPoolExecutor(2) as pool:
            while True:
                for task,future in list(active.items()):
                    if not future.done():
                        continue
                    try:
                        status=future.result()
                    except Exception as exc:
                        status=type(exc).__name__
                    revisit[task]=time.time()+(600 if status=='waiting_for_new_evidence' else 120)
                    del active[task]
                    print(task,status,flush=True)
                reached=len(load(OUT/'accepted.json'))>=100
                backoff=load(OUT/'github-budget.json').get('resume_at',0)
                if not reached and backoff<=time.time() and len(active)<2:
                    for row in candidates():
                        task=row['id']
                        if task in active or revisit.get(task,0)>time.time():
                            continue
                        folder=QUEUE/'prepare'/task
                        path=folder/'status.json'
                        if path.exists() and load(path)['status']=='needs_target_checkout_evidence':
                            active[task]=pool.submit(recover,row,folder)
                            if len(active)==2:
                                break
                save(QUEUE/'checkout-logs-status.json',dict(updated=time.time(),active_tasks=list(active),
                     worker_limit=2,backoff_until=backoff))
                if reached and not active:
                    return
                if active:
                    wait(list(active.values()),timeout=10,return_when=FIRST_COMPLETED)
                else:
                    time.sleep(30)


if __name__=='__main__':main()
