"""Continue cache-first collection in bounded rounds while the high-difficulty target is outstanding."""
import fcntl
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
from pathlib import Path

from collect import ROOT,load,save
from current_discovery import discover,REPOS,EXTRA,SCAN_WORKERS
from current_network import session, use_cli_account
from current_review import OUT
from current_report import refresh

def run_script(name):
    subprocess.run([sys.executable,str(ROOT/name)],cwd=ROOT.parent,check=True)

def main():
    with (OUT/'campaign.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        use_cli_account('cwci-hard100')
        while len(load(OUT/'accepted.json'))<100:
            shortlist=load(OUT/'difficulty-shortlist.json')
            preferred=list(dict.fromkeys(r['repository'] for r in shortlist if r['stage']=='candidate_for_image_preflight'))
            catalog=[load(f) for f in sorted((OUT/'library-discovery').glob('*.json'))]
            libraries=[r['repo'] for r in catalog if r.get('stars',0)>100 and not r.get('archived',True)]
            repos=list(dict.fromkeys(preferred+list(REPOS)+list(EXTRA)+libraries))
            now=datetime.now(timezone.utc)
            # Stable completed weeks avoid re-reading ever-changing run pages.
            end_of_last_week=now.date()-timedelta(days=now.weekday()+1)
            pending=[]
            for week in range(12):
                end=end_of_last_week-timedelta(days=7*week)
                period=(end-timedelta(days=6)).isoformat()+'..'+end.isoformat()
                for repo in repos:
                    path=OUT/'discovery'/(repo.replace('/','__')+'-'+period+'.json')
                    if not path.exists() or ('request_error_page' in load(path) and time.time()-path.stat().st_mtime>1800):
                        pending.append((repo,datetime.combine(end,datetime.min.time(),tzinfo=timezone.utc)))
            try:
                if pending:
                    with session(),ThreadPoolExecutor(SCAN_WORKERS,thread_name_prefix='probe_remote') as pool:
                        list(pool.map(lambda job:discover(job[0],job[1],2),pending[:12]))
                run_script('current_history.py')
                run_script('current_review.py')
                run_script('current_archive_leads.py')
                counts=refresh()
                save(OUT/'campaign-status.json',dict(updated=counts['updated_at'],remaining_windows=max(0,len(pending)-12),new_archives=counts['new_archives'],formal=counts['current_accepted'],workers={'scan':SCAN_WORKERS,'history':6,'github':4,'difficulty':12},repositories=len(repos)))
            except Exception as exc:
                print(type(exc).__name__,str(exc)[:300],flush=True)
                time.sleep(60)
            if not pending:time.sleep(1800)
if __name__=='__main__':main()
