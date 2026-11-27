"""Make verified PHP runtimes and Composer inputs available as soon as their inputs arrive."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
import fcntl
import hashlib
import time
import traceback

from collect import load, save
from current_php_calibration import BASES, CACHE, NATIVE, OUT, RUNTIME, materialize, prepare_runtime

STATE=OUT/'replay-queue/environments'


def cache_signature():
    status=CACHE/'status.json'
    if not status.is_file():
        return None
    digest=hashlib.sha256()
    for task in sorted(load(status)['both_locks_materialized']):
        digest.update(task.encode())
        digest.update((CACHE/'tasks'/task/'locks.json').read_bytes())
    return digest.hexdigest()


def main():
    STATE.mkdir(parents=True,exist_ok=True)
    with (STATE/'worker.lock').open('a') as lock, ThreadPoolExecutor(3) as pool:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        active={}
        completed={}
        retry={}
        while True:
            try:
                for key,(future,signature) in list(active.items()):
                    if not future.done():
                        continue
                    del active[key]
                    try:
                        result=future.result()
                        completed[key]=dict(signature=signature,verified=time.time(),result=result)
                        retry.pop(key,None)
                    except Exception as exc:
                        retry[key]=dict(after=time.time()+300,reason=repr(exc))
                reached=len(load(OUT/'accepted.json'))>=100
                if reached and not active:
                    return
                if not reached:
                    for version,base in BASES.items():
                        prior=completed.get(version,{})
                        if (version not in active and retry.get(version,{}).get('after',0)<=time.time()
                            and (time.time()-prior.get('verified',0)>=3600 or not (RUNTIME/version/'runtime.json').exists())):
                            active[version]=(pool.submit(prepare_runtime,version),base)
                    key='composer'
                    if key not in active and retry.get(key,{}).get('after',0)<=time.time():
                        signature=cache_signature()
                        prior=completed.get(key,{})
                        if signature and (signature!=prior.get('signature') or not (NATIVE/'manifest.json').exists() or
                                          time.time()-prior.get('verified',0)>=3600):
                            active[key]=(pool.submit(materialize),signature)
                save(STATE/'latest.json',dict(updated=time.time(),active=list(active),completed=completed,errors=retry))
                if active:
                    wait([f for f,_ in active.values()],timeout=15,return_when=FIRST_COMPLETED)
                else:
                    time.sleep(30)
            except Exception:
                traceback.print_exc()
                time.sleep(30)


if __name__=='__main__':
    main()
