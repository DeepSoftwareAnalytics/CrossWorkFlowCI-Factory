"""Serialize collectors that share an account and carry its GitHub backoff across invocations."""
from contextlib import contextmanager
import fcntl
import os
import subprocess
from datetime import datetime
import time
from collect import ROOT, github_read, load, save

def use_cli_account(worker):
    out=ROOT/'current-review'
    config=out/'github-account.json'
    if not config.exists():
        return
    account=load(config)
    # Resolve credentials with the signed-in CLI, including in child archive workers.
    for key in ('GH_TOKEN','GITHUB_TOKEN'):
        os.environ.pop(key,None)
    os.environ.update(GH_HOST='github.com', GH_CONFIG_DIR=account['config_dir'])
    receipt=out/'github-account'/f'{worker}.json'
    while True:
        budget=out/'github-budget.json'
        if budget.exists():
            delay=load(budget).get('resume_at',0)-time.time()
            if delay>0:
                time.sleep(min(delay,60))
                continue
        try:
            result=subprocess.run(['gh','api','--hostname','github.com','user','--jq','.login'],
                                  capture_output=True,text=True,timeout=20)
            login=result.stdout.strip() if result.returncode==0 else None
        except (OSError,subprocess.TimeoutExpired):
            login=None
        verified=bool(login and login.casefold()==account['login'].casefold())
        save(receipt,dict(worker=worker,pid=os.getpid(),login=login,verified=verified,
                          checked_at=datetime.now().astimezone().isoformat(timespec='seconds')))
        if verified:
            return
        time.sleep(60)


@contextmanager
def session():
    out=ROOT/'current-review'
    out.mkdir(exist_ok=True)
    state=out/'github-budget.json'
    with (out/'github-requests.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if state.is_file():
            data=load(state);github_read.restore(data['resume_at'],data['quotas'])
        try:
            while github_read.resume_at()>time.time():
                time.sleep(min(30,github_read.resume_at()-time.time()))
            yield
        finally:
            save(state,dict(resume_at=github_read.resume_at(),quotas=github_read.quota_status(),requests=github_read.stats()))
