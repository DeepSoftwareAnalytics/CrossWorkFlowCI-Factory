"""Freeze the union of exact Composer dist archives used by prepared runner trees."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha1, sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.request import urlopen
from zipfile import ZipFile
import fcntl
import json
import os
import re
import subprocess
import time

from current_replay_queue import OUT, QUEUE, ROOT, candidates, load, save

CACHE = OUT/'composer-inputs'
HISTORICAL_CACHE = ROOT.parent/'harder-prs/probes/larastan-2626/cache/dist'
DIST = re.compile(r'https://api\.github\.com/repos/([\w.-]+/[\w.-]+)/zipball/([0-9a-f]{40})')


def unpack_lock(row, repo, tree):
    proc = subprocess.run(['git','-C',repo,'show',tree+':composer.lock'],capture_output=True)
    if proc.returncode:
        return None
    lock = json.loads(proc.stdout)
    blobs = []
    for pkg in lock['packages']+lock.get('packages-dev',[]):
        dist = pkg.get('dist') or {}
        match = DIST.fullmatch(dist.get('url',''))
        ref = dist.get('reference')
        item = dict(package=pkg['name'],version=pkg['version'],original=dist)
        if pkg['type']=='metapackage':
            item['status']='metapackage'
        elif dist.get('type')=='path':
            path=Path(dist['url'])
            safe=not path.is_absolute() and '..' not in path.parts
            exists=safe and subprocess.run(['git','-C',repo,'cat-file','-e',tree+':'+str(path/'composer.json')],capture_output=True).returncode==0
            item['status']='in_tree' if exists else 'missing_in_tree_package'
        elif match and match[2]==ref and dist.get('type')=='zip':
            item.update(status='dist',slug=match[1],ref=ref)
        else:
            item['status']='unmapped_dist'
        blobs.append(item)
    return dict(tree=tree,lock_sha256=sha256(proc.stdout).hexdigest(),packages=blobs)


def freeze(item):
    slug,ref=item
    path=CACHE/'dist'/slug/(ref+'.zip')
    path.parent.mkdir(parents=True,exist_ok=True)
    cached=HISTORICAL_CACHE/(ref+'.zip')
    if not path.exists() and cached.exists():
        os.link(cached,path)
    if not path.exists():
        until=max(load(CACHE/'backoff.json')['until'] if (CACHE/'backoff.json').exists() else 0,
                  load(OUT/'github-budget.json').get('resume_at',0))
        if until>time.time():
            return dict(status='backoff',until=until)
        try:
            url='https://codeload.github.com/'+slug+'/legacy.zip/'+ref
            with urlopen(url,timeout=40) as source, NamedTemporaryFile(dir=path.parent) as tmp:
                while block:=source.read(1024*1024):tmp.write(block)
                tmp.flush()
                with ZipFile(tmp.name) as z:
                    if z.testzip() is not None:raise ValueError('invalid archive')
                os.link(tmp.name,path)
        except HTTPError as exc:
            if exc.code in (403,429):
                raw=exc.headers.get('Retry-After','')
                until=time.time()+max(120,int(raw) if raw.isdigit() else 120)
                with (CACHE/'backoff.lock').open('a') as lock:
                    fcntl.flock(lock,fcntl.LOCK_EX)
                    prev=load(CACHE/'backoff.json')['until'] if (CACHE/'backoff.json').exists() else 0
                    save(CACHE/'backoff.json',{'until':max(until,prev)})
            return dict(status='download_pending',http=exc.code)
    raw=path.read_bytes()
    with ZipFile(path) as z:
        if z.testzip() is not None:raise ValueError('invalid archive')
    return dict(status='cached',file=str(path.relative_to(CACHE)),sha256=sha256(raw).hexdigest(),sha1=sha1(raw).hexdigest())


def cycle():
    specs={}
    keys=set()
    for row in candidates():
        status=QUEUE/'prepare'/row['id']/'status.json'
        if not status.is_file():continue
        evidence=load(status)
        if evidence.get('status')!='runner_tree_prepared':continue
        repo=OUT/'source-preflight'/row['id']/'git'
        locks={side:unpack_lock(row,repo,evidence[side+'_tree']) for side in ('fault','patched')}
        if not all(locks.values()):continue
        specs[row['id']]=locks
        for spec in locks.values():
            keys.update((v['slug'],v['ref']) for v in spec['packages'] if v['status']=='dist')
    index_path=CACHE/'dist-index.json'
    index=load(index_path) if index_path.exists() else {}
    todo=[]
    for slug,ref in sorted(keys):
        k=slug+'@'+ref; result=index.get(k,{})
        if result.get('status')=='cached' and (CACHE/result['file']).exists():continue
        if result.get('retry_at',0)>time.time():continue
        todo.append((slug,ref))
    def one(item):
        try:result=freeze(item)
        except Exception as exc:result=dict(status='download_pending',error=type(exc).__name__)
        if result['status']!='cached':result['retry_at']=max(time.time()+300,result.get('until',0))
        return item,result
    with ThreadPoolExecutor(4) as pool:
        for (slug,ref),result in pool.map(one,todo):
            index[slug+'@'+ref]=result
            save(index_path,index)
    complete=[]
    for name,locks in specs.items():
        missing=[]
        for spec in locks.values():
            for item in spec['packages']:
                if item['status'] in ('metapackage','in_tree'):continue
                if item['status']=='dist':
                    proof=index.get(item['slug']+'@'+item['ref'],{})
                    if proof.get('status')=='cached' and (not item['original'].get('shasum') or item['original']['shasum']==proof['sha1']):
                        item.update(file=proof['file'],sha256=proof['sha256']);continue
                missing.append(item['package'])
        save(CACHE/'tasks'/name/'locks.json',dict(task=name,sides=locks,missing=sorted(set(missing))))
        if not missing:complete.append(name)
    save(CACHE/'status.json',dict(updated=time.time(),checked_pairs=len(specs),unique_dist=len(keys),
         cached_dist=sum(index.get(slug+'@'+ref,{}).get('status')=='cached' for slug,ref in keys),both_locks_materialized=complete))


if __name__=='__main__':
    CACHE.mkdir(exist_ok=True)
    with (CACHE/'worker.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        while len(load(OUT/'accepted.json'))<100:
            try:cycle()
            except Exception as exc:print(type(exc).__name__,str(exc)[:180],flush=True)
            time.sleep(90)
