"""Continuously schedule diagnostic matrix comparisons independently of the complete CI queue."""
from concurrent.futures import ThreadPoolExecutor
import fcntl
import hashlib
import json
from pathlib import Path
import time
import traceback

from capture_manifest import read_entries
from collect import ROOT, load, save
from current_pelican_trial import compare
from current_php_calibration import NATIVE, RUNTIME
from current_replay_queue import OUT, QUEUE, candidates
from replay_matrix import original_jobs

STATE = QUEUE/'matrix'
INTERVAL = 60


def fingerprint(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def execute(task,folder,cell):
    try:
        matched=compare(task_id=task,capture_folder=folder,cell=cell)
        return dict(status='matched' if matched else 'diagnostics_or_coverage_differ',
                    evidence=str(folder/cell['key']/'latest.json'))
    except Exception as exc:
        return dict(status='calibration_error',reason=repr(exc),traceback=traceback.format_exc(),
                    retry_at=time.time()+3600)


def run_once(workers, active, code):
    for sig,(future,receipt,workflow,job) in list(active.items()):
        if future.done():
            save(receipt,dict(future.result(),finished=time.time(),workflow=workflow,job=job))
            del active[sig]
    accepted = {(r['fault'], r['success']) for r in load(OUT/'accepted.json')}
    rows = {(r['fault'], r['success']): r for r in candidates() if (r['fault'], r['success']) not in accepted}
    cache = load(NATIVE/'manifest.json') if (NATIVE/'manifest.json').is_file() else {}
    report = dict(started=time.time(), scope='diagnostic_only', tasks={}, errors=[])
    jobs = {}
    for manifest in sorted((OUT/'image-inputs').glob('*/actions/manifest.json')):
        folder = manifest.parent.parent
        try:
            entries = read_entries(manifest)
            heads = {side: {r['head'] for r in entries if r['side']==side} for side in ('fault','repair')}
            if any(len(v)!=1 for v in heads.values()):
                continue
            row = rows.get((next(iter(heads['fault'])), next(iter(heads['repair']))))
            if not row:
                continue
            cells, holds = original_jobs(folder, row)
            task = row['id']
            view = report['tasks'].setdefault(task,dict(jobs=[],pending=[]))
            view['pending'].extend(holds)
            for cell in cells:
                item = dict(workflow=cell['workflow'], job=cell['job'], steps=cell['failed_steps'])
                view['jobs'].append(item)
                if 'key' not in cell:
                    item['status']='needs_offline_adapter'
                    continue
                runtime = RUNTIME/cell['version']/'runtime.json'
                prep = QUEUE/'prepare'/task/'status.json'
                if (task not in cache.get('tasks',[]) or not runtime.is_file()
                        or not prep.is_file() or load(prep)['status']!='runner_tree_prepared'):
                    item['status']='waiting_for_inputs'
                    continue
                image = load(runtime)['image']
                hold = folder/'coverage-review.json'
                if cell['kind']=='sqlite' and hold.is_file() and load(hold).get('image')==image:
                    item['status']='documented_coverage_gap'
                    continue
                sig = fingerprint(task,cell,code,load(prep)['patch_sha256'],image,cache.get('files',{}))
                receipt = STATE/'jobs'/sig/'result.json'
                if receipt.exists():
                    previous = load(receipt)
                    if previous.get('retry_at',0) <= 0 or previous['retry_at']>time.time():
                        item['status']=previous['status']
                        continue
                item['status']='queued'
                jobs[sig]=(task,folder,cell,item,receipt)
        except Exception as exc:
            report['errors'].append(dict(manifest=str(manifest),reason=repr(exc)))
    for sig,(task,folder,cell,item,receipt) in jobs.items():
        if sig not in active and len(active)<2:
            active[sig]=(workers.submit(execute,task,folder,cell),receipt,item['workflow'],item['job'])
        if sig in active:
            item['status']='running'
    report['finished']=time.time()
    save(STATE/'latest.json',report)


def main():
    STATE.mkdir(parents=True,exist_ok=True)
    with (STATE/'worker.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        code=[hashlib.sha256((ROOT/file).read_bytes()).hexdigest() for file in
              ('replay_matrix.py','current_matrix_queue.py','current_pelican_trial.py')]
        with ThreadPoolExecutor(2) as workers:
            active={}
            while len(load(OUT/'accepted.json'))<100:
                try:
                    run_once(workers,active,code)
                except Exception:
                    traceback.print_exc()
                time.sleep(10 if active else INTERVAL)



if __name__=='__main__':
    main()
