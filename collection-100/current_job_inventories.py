"""Fill exact run-attempt job inventories already requested by the offline packager."""
import fcntl
import time
import traceback

from bundle_factory import STATE, inventory_file, verified_jobs
from collect import load, save
from audit import api
from current_network import session, use_cli_account
from current_replay_queue import OUT, QUEUE


def fetch(request):
    base=f"repos/{request['repository']}/actions/runs/{request['run']}/attempts/{request['attempt']}/jobs"
    jobs=[]
    total=None
    for page in range(1,101):
        with session():
            data=api(f'{base}?per_page=100&page={page}')
        if not isinstance(data.get('jobs'),list) or (total is not None and data.get('total_count')!=total):
            break
        total=data['total_count']
        jobs.extend(data['jobs'])
        if len(jobs)>=total or len(data['jobs'])<100:
            break
    result=dict(total_count=total,jobs=jobs)
    if not verified_jobs(result,request):
        raise ValueError('Job IDs, SHA, attempt or pagination incomplete')
    save(inventory_file(request),result)
    return len(jobs)


def requests():
    found={}
    for path in STATE.glob('tasks/*/plan.json'):
        plan=load(path)
        for blocker in plan['blockers']:
            req=blocker.get('inventory_request')
            if req and not inventory_file(req).is_file():
                dest=inventory_file(req)
                rank=(len(plan['blockers']),req['run'])
                if dest not in found or rank<found[dest][0]:
                    found[dest]=(rank,req)
    return [req for _,req in sorted(found.values(),key=lambda item:item[0])]


def main():
    folder=QUEUE/'job-inventories'
    folder.mkdir(exist_ok=True)
    with (folder/'worker.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        use_cli_account('cwci-job-inventories')
        while len(load(OUT/'accepted.json'))<100:
            try:
                pending=requests()
                for req in pending[:]:
                    dest=inventory_file(req)
                    failure=dest.with_suffix('.retry.json')
                    if failure.exists() and load(failure)['retry_at']>time.time():continue
                    try:
                        fetch(req)
                    except Exception as exc:
                        save(failure,dict(reason=repr(exc),retry_at=time.time()+21600))
                    save(folder/'latest.json',dict(updated=time.time(),ready=sum(not f.name.endswith('.retry.json') for f in folder.glob('*/*.json')),
                         current=req,completed=dest.is_file()))
            except Exception:
                traceback.print_exc()
            time.sleep(30)


if __name__=='__main__':
    main()
