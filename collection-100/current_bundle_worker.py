"""Run the candidate package factory under the campaign's hourly worker supervisor."""
import fcntl
import time
import traceback
from bundle_factory import STATE, scan
from collect import load, save
from audit import api, cached
from current_network import session, use_cli_account
from current_replay_queue import OUT

def prepare_sources(reports):
    """Fetch exact revisions after the scan, leaving offline planning cache-only."""
    endpoints={b['source_endpoint'] for r in reports for b in r['blockers'] if 'source_endpoint' in b}
    path=STATE/'reusable-source-retries.json'
    retries=load(path) if path.exists() else {}
    now=time.time()
    due=sorted(e for e in endpoints if retries.get(e,0)<=now and not cached(e))
    if not due or load(OUT/'github-budget.json').get('resume_at',0)>now:
        return False
    use_cli_account('cwci-bundles')
    fetched=False
    with session():
        for endpoint in due[:8]:
            if api(endpoint):
                retries.pop(endpoint,None)
                fetched=True
            else:
                retries[endpoint]=time.time()+3600
    save(path,retries)
    return fetched


if __name__=='__main__':
    STATE.mkdir(parents=True,exist_ok=True)
    with (STATE/'worker.lock').open('a') as worker:
        fcntl.flock(worker,fcntl.LOCK_EX|fcntl.LOCK_NB)
        while len(load(OUT/'accepted.json'))<100:
            try:
                with (STATE/'factory.lock').open('a') as lock:
                    fcntl.flock(lock,fcntl.LOCK_EX)
                    reports=scan(pull=True)
                if prepare_sources(reports):
                    continue
            except Exception:
                traceback.print_exc()
            time.sleep(300)
