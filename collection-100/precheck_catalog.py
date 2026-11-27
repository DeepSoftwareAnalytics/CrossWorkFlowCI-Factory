"""Batch catalog-only negative controls in the same offline image used by the full scorer."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
from uuid import uuid4
from collect import ROOT,save
from minimum_patch import BENCH
from replay import PLATFORM_IMAGE
from minimum_precheck import formatter_verdict

def read_results(task, folder, fault, *, archived=False):
    """Replay the parser on a saved transcript without starting the CI jobs again."""
    updates = {}
    for line in (folder/'precheck.log').read_text().splitlines():
        if not line.startswith('FORMAT_RESULT '):
            continue
        row=json.loads(line.removeprefix('FORMAT_RESULT '))
        digest=row['patch_sha256']
        if len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):
            raise ValueError('Malformed candidate digest')
        directory=folder/digest
        if (row['task'],row['fault'])!=(task,fault) or hashlib.sha256((directory/'candidate.patch').read_bytes()).hexdigest()!=digest:
            raise ValueError('Precheck provenance mismatch')
        target=directory/'formatter.json'
        if target in updates:raise ValueError('Duplicate candidate in precheck log')
        saved=dict(row,image=PLATFORM_IMAGE)
        if archived:
            previous=json.loads(target.read_text())
            if any(previous.get(k)!=saved.get(k) for k in ('task','fault','patch_sha256','image','output','returncode')):
                raise ValueError('Saved receipt does not match the raw transcript')
            if row['outcome']=='inconclusive':
                saved['outcome']=formatter_verdict(row['output'],row.get('returncode'))
            saved['original_outcome']=row['outcome']
        updates[target]=saved
    if not updates:raise ValueError('No formatter results in transcript')
    for target, row in updates.items():
        save(target,row)
    print('Formatter-only results:',dict(Counter(row['outcome'] for row in updates.values())),flush=True)

def precheck(task, *, from_log=False):
    folder=ROOT/'tasks'/task/'minimum'
    if not folder.is_dir():raise ValueError('Prepare the patch subsets before running prechecks')
    spec=next(t for t in json.loads((BENCH/'verified.json').read_text()) if t['id']==task)
    if from_log:
        read_results(task,folder,spec['bad'],archived=True)
        return
    from developer_batch import batch_for_minimum
    batch_for_minimum(task)
    container='cwci-precheck-'+uuid4().hex
    cmd=['docker','create','--name',container,'--pull=never','--network','none','--read-only','--cap-drop','ALL',
         '--security-opt','no-new-privileges','--user','65534:65534','--cpus','1.5','--memory','2200m',
         '--pids-limit','150','--tmpfs','/tmp:rw,exec,nosuid,size=1500m,mode=1777']
    for src,dst in [(BENCH/'runtime','/runtime'),(BENCH/'sources'/spec['repo'].replace('/','__'),'/source'),
                    (BENCH/'worker.py','/worker.py'),(BENCH/'minimum_precheck.py','/minimum_precheck.py'),
                    (BENCH/'candidate-registry.json','/registry.json'),(folder,'/candidates')]:
        cmd+=['-v',f'{src}:{dst}:ro']
    cmd += [PLATFORM_IMAGE,'python3','/minimum_precheck.py',task]
    try:
        subprocess.run(cmd,check=True,capture_output=True,timeout=60)
        with (folder/'precheck.log').open('w') as log:
            result=subprocess.run(['docker','start','-a',container],stdout=log,stderr=subprocess.STDOUT,timeout=360)
        if result.returncode:
            raise RuntimeError('Precheck failed; see precheck.log')
        read_results(task,folder,spec['bad'])
    except (subprocess.TimeoutExpired,subprocess.CalledProcessError,RuntimeError) as exc:
        save(folder/'precheck-status.json',dict(status='deferred_infrastructure',reason=str(exc)[:500]))
        raise
    finally:
        subprocess.run(['docker','rm','-f',container],capture_output=True,timeout=20)
if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument('task')
    cli.add_argument('--from-log',action='store_true',help='Reclassify verified archived receipts without Docker')
    args=cli.parse_args()
    try:precheck(args.task,from_log=args.from_log)
    except ValueError as exc:cli.exit(2,str(exc)+"\n")
