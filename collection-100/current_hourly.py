"""Check the running collection hourly and advance blocked stages using the existing workers."""
from datetime import datetime
import fcntl
from pathlib import Path
import shlex
import os
import subprocess
import sys
import time
import traceback

from capture_manifest import read_entries
from collect import ROOT, load, save
from current_replay_queue import OUT, QUEUE, candidates, first_round_metrics

LOG = OUT / 'hourly'
WORKERS = {'cwci-job-inventories': 'current_job_inventories.py', 'cwci-bundles': 'current_bundle_worker.py', 'cwci-hard100': 'current_campaign.py', 'cwci-checkout-logs': 'current_checkout_logs.py',
           'cwci-environments': 'current_environments.py', 'cwci-captures': 'current_capture_queue.py', 'cwci-matrix': 'current_matrix_queue.py', 'cwci-replay-queue': 'current_replay_queue.py', 'cwci-composer-inputs': 'current_composer_inputs.py'}


def stamp():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def ensure_worker(name, script):
    if subprocess.run(['tmux','has-session','-t','='+name],capture_output=True).returncode == 0:
        return None
    log = OUT / (script.removeprefix('current_') + '.hourly-worker.log')
    command = 'exec ' + shlex.join([sys.executable, '-u', str(ROOT/script)]) + ' >> ' + shlex.quote(str(log)) + ' 2>&1'
    subprocess.run(['tmux','new-session','-d','-s',name,'-c',str(ROOT.parent),command],check=True)
    return 'started '+name


def snapshot():
    accepted = load(OUT/'accepted.json')
    cutoff = time.time()-3600
    pairs = {(r['fault'],r['success']) for r in accepted}
    queue = load(QUEUE/'status.json')
    budget = load(OUT/'github-budget.json')
    return dict(at=stamp(), accepted=len(pairs), recent_acceptances=sum(
        datetime.fromisoformat(r['review_date']).timestamp()>=cutoff for r in accepted),
        archives=load(OUT/'progress.json')['new_archives'], shortlisted=queue['shortlisted'],
        supported=queue['supported_bundles'], active=queue['active'],
        **first_round_metrics(), backoff_until=budget.get('resume_at',0))


def capture_one(row, key):
    path = OUT/'image-inputs'/key/'actions'
    log = LOG/(key+'.log')
    with log.open('a') as stream:
        result = subprocess.run([sys.executable, str(OUT/'image-tools/capture_target_runs.py'),row['id'],key],
            cwd=ROOT.parent,stdout=stream,stderr=subprocess.STDOUT,timeout=240)
    if result.returncode:
        raise RuntimeError('run capture incomplete: '+str(log))
    save(path/'hourly-complete.json',dict(task=row['id'],at=stamp()))
    return 'archived workflow runs for '+row['id']


def capture_index(errors):
    index = {}
    for manifest in (OUT/'image-inputs').glob('*/actions/manifest.json'):
        try:
            entries = read_entries(manifest)
        except (OSError, ValueError) as exc:
            errors.append(dict(action='read capture manifest', file=str(manifest), reason=str(exc)))
            continue
        key = frozenset((row['side'], row['head'], row['path']) for row in entries)
        if key:
            index[key] = manifest.parent.parent
    return index


def cycle():
    before = snapshot()
    report = dict(started=stamp(), before=before, actions=[], errors=[])
    file = LOG / (datetime.now().astimezone().strftime('%Y%m%d-%H%M%S')+'.json')
    def persist():
        save(file,report)
        save(LOG/'latest.json',report)
    persist()
    def perform(action, func, *args):
        try:
            result=func(*args)
            if result is not None:
                report['actions'].append(dict(action=action,result=result))
        except Exception as exc:
            report['errors'].append(dict(action=action,reason=str(exc)[:500]))
        persist()
    for name,script in WORKERS.items():
        perform('worker health',ensure_worker,name,script)
    waiting=[r for r in candidates() if (QUEUE/'prepare'/r['id']/'status.json').is_file()
             and load(QUEUE/'prepare'/r['id']/'status.json')['status']=='runner_tree_prepared']
    accepted={(r['fault'],r['success']) for r in load(OUT/'accepted.json')}
    waiting=[r for r in waiting if (r['fault'],r['success']) not in accepted]
    report['prepared_waiting']=len(waiting)
    if waiting and before['supported']<len(waiting):
        report['bottleneck']='frozen_environment_coverage'
        for stage in ('captures','environments'):
            status=QUEUE/stage/'latest.json'
            if status.exists():
                report[stage+'_queue']=load(status)
    elif before['backoff_until']>time.time():
        report['bottleneck']='remote_backoff'
    else:
        report['bottleneck']='inspect_candidates_and_worker_health'
    report.update(finished=stamp(),after=snapshot())
    persist()
    print(stamp(),report['bottleneck'],len(report['actions']),'actions',len(report['errors']),'errors',flush=True)


def main(run_now=False):
    LOG.mkdir(exist_ok=True)
    with (LOG/'worker.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if len(load(OUT/'accepted.json'))>=100:
            return
        latest=LOG/'latest.json'
        if latest.is_file() and not run_now:
            last=load(latest)
            delay=3600 if last.get('finished') else 300
            due=datetime.fromisoformat(last.get('failed_at') or last['started']).timestamp()+delay
            time.sleep(max(0,due-time.time()))
        if len(load(OUT/'accepted.json'))>=100:
            return
        try:
            cycle()
        except Exception as exc:
            failed=stamp()
            record=load(latest) if latest.exists() else {}
            if not record or record.get('finished') or record.get('failed_at'):
                record=dict(started=failed,errors=[])
            record.update(failed_at=failed,traceback=traceback.format_exc())
            record['errors'].append(dict(action='hourly cycle',reason=str(exc)[:500]))
            filename=datetime.fromisoformat(record['started']).strftime('%Y%m%d-%H%M%S')+'.json'
            save(LOG/filename,record)
            save(latest,record)
            print(failed,record['traceback'],flush=True)
    # Reload updated adapters and policies between hourly rounds.
    os.execv(sys.executable,[sys.executable,'-u',str(Path(__file__).resolve())])


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--now', action='store_true', help='run this check immediately, then resume the hourly schedule')
    main(parser.parse_args().now)
